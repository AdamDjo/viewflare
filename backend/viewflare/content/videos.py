"""Video stats: fetch every video of the YouTube accounts and store them, within quota."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from viewflare.content import changes, history
from viewflare.core import features, switch
from viewflare.core.db import Connection, transaction
from viewflare.platforms import youtube

# The YouTube Data API gives each project 10,000 units a day, reset at midnight Pacific time.
DAILY_QUOTA = 10_000
# A refresh stops here, leaving a margin for adding channels the same day.
REFRESH_BUDGET = 9_000
QUOTA_TIMEZONE = ZoneInfo("America/Los_Angeles")
# A video gone from its channel (deleted or made private) leaves the list at once, and is
# deleted with its history if it has not come back after this long.
REMOVED_KEPT_DAYS = 30

# One refresh at a time: a second one asked for meanwhile is refused, not queued, so two
# clicks never spend the quota twice.
_refresh_locks: dict[int | None, threading.Lock] = {}


class QuotaExceeded(youtube.YouTubeError):
    """Today's quota budget is spent: no more calls until the quota resets."""


class RefreshRunning(RuntimeError):
    """Another refresh is already fetching videos."""


@dataclass
class RefreshResult:
    """How a refresh went: accounts refreshed, and the error of each one that failed."""

    refreshed: int = 0
    errors: list[str] = field(default_factory=list)


def quota_day(now: datetime | None = None) -> str:
    """The YouTube quota day, as YYYY-MM-DD in Pacific time."""
    return (now or datetime.now(UTC)).astimezone(QUOTA_TIMEZONE).date().isoformat()


def quota_used(conn: Connection, platform: str = "youtube") -> int:
    row = conn.execute(
        "SELECT units FROM api_usage WHERE platform = %s AND day = %s", (platform, quota_day())
    ).fetchone()
    return row["units"] if row else 0


def record_usage(conn: Connection, units: int, platform: str = "youtube") -> None:
    """Count units as spent, committed at once: a failed call still costs quota."""
    with transaction(conn):
        conn.execute(
            "INSERT INTO api_usage (platform, day, units) VALUES (%s, %s, %s) "
            "ON CONFLICT (platform, day) DO UPDATE SET units = api_usage.units + excluded.units",
            (platform, quota_day(), units),
        )


def _store(
    conn: Connection,
    account_id: int,
    videos: list[youtube.YouTubeVideo],
    keep_history: bool = True,
    keep_changes: bool = True,
) -> None:
    """Replace an account's videos with the ones just fetched and add them to their history,
    in one transaction; then recompute the figures drawn from that history.

    Without `keep_history` (the channel switched "Stats history" off) no snapshot is stored.
    A title or thumbnail different from the stored one is recorded in the change log, unless
    `keep_changes` is off; a video not stored yet has nothing to differ from.
    """
    now = datetime.now(UTC).replace(microsecond=0)
    synced_at = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    found = changes.find_changes(changes.known_values(conn, account_id), videos)
    with transaction(conn):
        conn.executemany(
            "INSERT INTO videos (account_id, platform_id, title, published_at, thumbnail_url, "
            "duration_seconds, views, likes, comments, synced_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (account_id, platform_id) DO UPDATE SET title = excluded.title, "
            "published_at = excluded.published_at, thumbnail_url = excluded.thumbnail_url, "
            "duration_seconds = excluded.duration_seconds, "
            "views = excluded.views, likes = excluded.likes, comments = excluded.comments, "
            "synced_at = excluded.synced_at, removed_at = NULL",
            [
                (
                    account_id,
                    video.video_id,
                    video.title,
                    video.published_at,
                    video.thumbnail_url,
                    video.duration_seconds,
                    video.views,
                    video.likes,
                    video.comments,
                    synced_at,
                )
                for video in videos
            ],
        )
        if keep_changes:
            changes.record(conn, account_id, found, synced_at)
        conn.execute(
            "UPDATE videos SET removed_at = coalesce(removed_at, %s) WHERE account_id = %s "
            "AND platform_id <> ALL(%s::text[])",
            (synced_at, account_id, [video.video_id for video in videos]),
        )
        conn.execute(
            "DELETE FROM videos WHERE account_id = %s "
            "AND removed_at < %s::timestamptz - make_interval(days => %s)",
            (account_id, synced_at, REMOVED_KEPT_DAYS),
        )
        taken_at = int(now.timestamp())
        if keep_history:
            history.record_snapshots(conn, account_id, taken_at)
            history.thin_snapshots(conn, account_id, taken_at)
        conn.execute(
            "UPDATE accounts SET videos_synced_at = %s, videos_error = NULL WHERE id = %s",
            (synced_at, account_id),
        )
    if keep_history:
        history.update_metrics(conn, account_id, taken_at)


def refresh_cost(conn: Connection) -> int:
    """About how many quota units one refresh of every active YouTube account takes."""
    rows = conn.execute(
        "SELECT accounts.channel_id, "
        "(SELECT count(*) FROM videos WHERE videos.account_id = accounts.id "
        "AND videos.removed_at IS NULL) AS videos FROM accounts "
        "JOIN channels ON channels.id = accounts.channel_id "
        "WHERE accounts.user_id = viewflare_user_id() AND accounts.platform = 'youtube' "
        "AND accounts.platform_id IS NOT NULL "
        "AND accounts.archived_at IS NULL AND channels.archived_at IS NULL"
    ).fetchall()
    off = features.disabled_channels(conn, "video_stats")
    # Scheduled videos of a connected account: its latest uploads, then the private ones.
    scheduled = sum(
        row["channel_id"] not in features.disabled_channels(conn, "release_calendar")
        for row in conn.execute(
            "SELECT accounts.channel_id FROM google_connections g "
            "JOIN accounts ON accounts.id = g.account_id "
            "JOIN channels ON channels.id = accounts.channel_id "
            "WHERE accounts.user_id = viewflare_user_id() AND accounts.archived_at IS NULL "
            "AND channels.archived_at IS NULL "
            "AND NOT g.needs_reconnect"
        )
    )
    # The uploads playlist, then a page and its stats for every 50 videos.
    return 2 * scheduled + sum(
        1 + 2 * max(1, -(-row["videos"] // youtube.PAGE_SIZE))
        for row in rows
        if row["channel_id"] not in off
    )


def refresh_youtube_videos(
    conn: Connection, api_key: str, budget: int = REFRESH_BUDGET
) -> RefreshResult:
    """Fetch the videos of every active YouTube account and store their public stats.

    A channel that switched off "Video stats" is skipped: no call is made for it.

    An account that fails keeps its last videos and records the error; the others go on.
    Once `budget` units are spent today, the remaining accounts wait for the next day.
    Raises RefreshRunning when another refresh has not finished yet.
    """

    def spend(units: int) -> None:
        if quota_used(conn) + units > budget:
            raise QuotaExceeded(
                "Today's YouTube quota is used up. Videos refresh again after midnight "
                "Pacific time."
            )
        record_usage(conn, units)

    result = RefreshResult()
    if not switch.network_on(conn, "youtube"):
        return result
    refresh_lock = _refresh_locks.setdefault(conn.user_id, threading.Lock())
    if not refresh_lock.acquire(blocking=False):
        raise RefreshRunning("Videos are already refreshing. Wait for it to finish.")
    try:
        accounts = conn.execute(
            "SELECT accounts.id, accounts.channel_id, accounts.platform_id FROM accounts "
            "JOIN channels ON channels.id = accounts.channel_id "
            "WHERE accounts.user_id = viewflare_user_id() AND accounts.platform = 'youtube' "
            "AND accounts.platform_id IS NOT NULL "
            "AND accounts.archived_at IS NULL AND channels.archived_at IS NULL "
            "ORDER BY accounts.id"
        ).fetchall()
        no_stats = features.disabled_channels(conn, "video_stats")
        no_history = features.disabled_channels(conn, "stats_history")
        no_changes = features.disabled_channels(conn, changes.FEATURE)
        for account in accounts:
            if account["channel_id"] in no_stats:
                continue
            subscribers: list[int | None] = []
            try:
                videos = youtube.fetch_videos(
                    account["platform_id"], api_key, spend, subscribers.append
                )
            except (youtube.YouTubeError, KeyError, TypeError, ValueError) as exc:
                message = (
                    str(exc)
                    if isinstance(exc, youtube.YouTubeError)
                    else "YouTube sent a reply ViewFlare does not understand."
                )
                with transaction(conn):
                    conn.execute(
                        "UPDATE accounts SET videos_error = %s WHERE id = %s",
                        (message, account["id"]),
                    )
                result.errors.append(message)
                continue
            _store(
                conn,
                account["id"],
                videos,
                account["channel_id"] not in no_history,
                account["channel_id"] not in no_changes,
            )
            with transaction(conn):
                conn.execute(
                    "UPDATE accounts SET subscribers = %s WHERE id = %s",
                    (subscribers[0], account["id"]),
                )
            result.refreshed += 1
    finally:
        refresh_lock.release()
    return result
