"""Video stats: fetch every video of the YouTube accounts and store them, within quota."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from viewflare import youtube

# The YouTube Data API gives each project 10,000 units a day, reset at midnight Pacific time.
DAILY_QUOTA = 10_000
# A refresh stops here, leaving a margin for adding channels the same day.
REFRESH_BUDGET = 9_000
QUOTA_TIMEZONE = ZoneInfo("America/Los_Angeles")

# One refresh at a time: a second one asked for meanwhile is refused, not queued, so two
# clicks never spend the quota twice.
_refresh_lock = threading.Lock()


class QuotaExceeded(youtube.YouTubeError):
    """Today's quota budget is spent: no more calls until the quota resets."""


class RefreshRunning(RuntimeError):
    """Another refresh is already fetching videos."""


def quota_day(now: datetime | None = None) -> str:
    """The YouTube quota day, as YYYY-MM-DD in Pacific time."""
    return (now or datetime.now(UTC)).astimezone(QUOTA_TIMEZONE).date().isoformat()


def quota_used(conn: sqlite3.Connection, platform: str = "youtube") -> int:
    row = conn.execute(
        "SELECT units FROM api_usage WHERE platform = ? AND day = ?", (platform, quota_day())
    ).fetchone()
    return row["units"] if row else 0


def record_usage(conn: sqlite3.Connection, units: int, platform: str = "youtube") -> None:
    """Count units as spent, committed at once: a failed call still costs quota."""
    with conn:
        conn.execute(
            "INSERT INTO api_usage (platform, day, units) VALUES (?, ?, ?) "
            "ON CONFLICT (platform, day) DO UPDATE SET units = units + excluded.units",
            (platform, quota_day(), units),
        )


def _store(conn: sqlite3.Connection, account_id: int, videos: list[youtube.YouTubeVideo]) -> None:
    """Replace an account's videos with the ones just fetched, in one transaction."""
    synced_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    with conn:
        conn.executemany(
            "INSERT INTO videos (account_id, platform_id, title, published_at, thumbnail_url, "
            "duration_seconds, views, likes, comments, synced_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (account_id, platform_id) DO UPDATE SET title = excluded.title, "
            "published_at = excluded.published_at, thumbnail_url = excluded.thumbnail_url, "
            "duration_seconds = excluded.duration_seconds, "
            "views = excluded.views, likes = excluded.likes, comments = excluded.comments, "
            "synced_at = excluded.synced_at",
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
        # Videos gone from the channel (deleted or made private) leave the list.
        conn.execute(
            "DELETE FROM videos WHERE account_id = ? "
            "AND platform_id NOT IN (SELECT value FROM json_each(?))",
            (account_id, json.dumps([video.video_id for video in videos])),
        )
        conn.execute(
            "UPDATE accounts SET videos_synced_at = ?, videos_error = NULL WHERE id = ?",
            (synced_at, account_id),
        )


def refresh_youtube_videos(
    conn: sqlite3.Connection, api_key: str, budget: int = REFRESH_BUDGET
) -> None:
    """Fetch the videos of every active YouTube account and store their public stats.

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

    if not _refresh_lock.acquire(blocking=False):
        raise RefreshRunning("Videos are already refreshing. Wait for it to finish.")
    try:
        accounts = conn.execute(
            "SELECT accounts.id, accounts.platform_id FROM accounts "
            "JOIN channels ON channels.id = accounts.channel_id "
            "WHERE accounts.platform = 'youtube' AND accounts.platform_id IS NOT NULL "
            "AND accounts.archived_at IS NULL AND channels.archived_at IS NULL "
            "ORDER BY accounts.id"
        ).fetchall()
        for account in accounts:
            try:
                videos = youtube.fetch_videos(account["platform_id"], api_key, spend)
            except (youtube.YouTubeError, KeyError, TypeError, ValueError) as exc:
                message = (
                    str(exc)
                    if isinstance(exc, youtube.YouTubeError)
                    else "YouTube sent a reply ViewFlare does not understand."
                )
                with conn:
                    conn.execute(
                        "UPDATE accounts SET videos_error = ? WHERE id = ?",
                        (message, account["id"]),
                    )
                continue
            _store(conn, account["id"], videos)
    finally:
        _refresh_lock.release()
