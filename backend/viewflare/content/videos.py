"""Video stats of the YouTube accounts: what to read, store it, within quota.

Each refresh asks for the videos that need it, 50 at a time across the channels:

- the uploads list: only its first page, for new videos; all of it once a day;
- videos younger than `history.HOURLY_AGE`, and those whose comments are followed: every time;
- older videos: once a day, and earlier when a call has room left for them, at no cost, so one
  that takes off again is noticed sooner.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from viewflare.content import changes, history, youtube_reader
from viewflare.core import features, limits, switch
from viewflare.core.db import Connection, Row, transaction, update_lock
from viewflare.core.limits import (
    DAILY_QUOTA,
    QUOTA_TIMEZONE,
    REFRESH_BUDGET,
    quota_day,
    quota_used,
)
from viewflare.platforms import youtube

__all__ = ["DAILY_QUOTA", "QUOTA_TIMEZONE", "REFRESH_BUDGET", "quota_day", "quota_used"]

# A video gone from its channel (deleted or made private) leaves the list at once, and is
# deleted with its history if it has not come back after this long.
REMOVED_KEPT_DAYS = 30
# What is read once a day is read again from this age: hourly runs then never leave it a day.
DAILY = timedelta(hours=23)
# The newest videos with comments, whose comments are followed.
COMMENTED_VIDEOS = 10


class QuotaExceeded(youtube.YouTubeError):
    """Today's quota budget is spent: no more calls until the quota resets."""


class RefreshRunning(RuntimeError):
    """Another refresh is already fetching videos."""


@dataclass
class RefreshResult:
    """How a refresh went: accounts refreshed, and the error of each one that failed."""

    refreshed: int = 0
    errors: list[str] = field(default_factory=list)
    # The user's limit for today is reached: nothing is wrong, the rest waits.
    paused: bool = False


def record_usage(conn: Connection, units: int, platform: str = "youtube") -> None:
    """Count units as spent, committed at once: a failed call still costs quota."""
    with transaction(conn):
        conn.execute(
            "INSERT INTO api_usage (platform, day, units) VALUES (%s, %s, %s) "
            "ON CONFLICT (platform, day) DO UPDATE SET units = api_usage.units + excluded.units",
            (platform, quota_day(), units),
        )


def charge(conn: Connection, units: int, platform: str = "youtube") -> None:
    """Count units against the user of this connection: what their request would have cost had
    they been alone. A call shared by several users counts in full for each of them, so their
    counts add up to more than `quota_used`, and none tells anything about the others."""
    if not units:
        return
    with transaction(conn):
        conn.execute(
            "INSERT INTO user_api_usage (platform, day, units) VALUES (%s, %s, %s) "
            "ON CONFLICT (user_id, platform, day) "
            "DO UPDATE SET units = user_api_usage.units + excluded.units",
            (platform, quota_day(), units),
        )


def reader(conn: Connection, api_key: str, budget: int = REFRESH_BUDGET) -> youtube_reader.Reader:
    """A reader whose calls are counted on `conn`, and stop at `budget` units today."""

    def spend() -> None:
        if quota_used(conn) + 1 > budget:
            raise QuotaExceeded(
                "Today's YouTube quota is used up. Videos and comments refresh again after "
                "midnight Pacific time."
            )
        record_usage(conn, 1)

    return youtube_reader.Reader(api_key, spend)


def _batches(count: int) -> int:
    return -(-count // youtube.PAGE_SIZE)


def comment_window(conn: Connection, account_id: int) -> list[Row]:
    """The videos whose comments are followed, newest first, with the count they had when the
    comments were last read."""
    # Videos with no comments (or comments turned off: NULL) cost nothing.
    return conn.execute(
        "SELECT platform_id, comments, comments_read, comments_read_at FROM videos "
        "WHERE user_id = viewflare_user_id() AND account_id = %s AND removed_at IS NULL "
        "AND comments > 0 ORDER BY published_at DESC, id LIMIT %s",
        (account_id, COMMENTED_VIDEOS),
    ).fetchall()


def _accounts(conn: Connection, account_id: int | None = None) -> list[Row]:
    """The YouTube accounts whose videos are read."""
    if not switch.network_on(conn, "youtube"):
        return []
    no_stats = features.disabled_channels(conn, "video_stats")
    rows = conn.execute(
        "SELECT accounts.id, accounts.channel_id, accounts.platform_id, "
        "accounts.videos_synced_at, accounts.videos_listed_at, accounts.videos_error "
        "FROM accounts JOIN channels ON channels.id = accounts.channel_id "
        "WHERE accounts.user_id = viewflare_user_id() AND accounts.platform = 'youtube' "
        "AND accounts.platform_id IS NOT NULL "
        "AND accounts.archived_at IS NULL AND channels.archived_at IS NULL "
        "AND (%s::bigint IS NULL OR accounts.id = %s) ORDER BY accounts.id",
        (account_id, account_id),
    ).fetchall()
    return [row for row in rows if row["channel_id"] not in no_stats]


@dataclass
class _Plan:
    """What one refresh asks for one account."""

    account: Row
    subscribers: int | None
    # Videos read now.
    due: list[str]
    # (read at, ID) of the others: read only where a call has room.
    spare: list[tuple[str, str]]
    # Stored videos no longer in the uploads list.
    gone: list[str]
    # Whether the whole uploads list was read.
    listed: bool
    pages: int
    # Some videos were left for another day, for want of units.
    cut: bool = False


def _older_than(moment: str | None, age: timedelta, now: datetime) -> bool:
    return moment is None or now - datetime.fromisoformat(moment) >= age


def _plan(
    conn: Connection,
    account: Row,
    channel: youtube.ChannelStats | None,
    reader: youtube_reader.Reader,
    now: datetime,
    max_age: timedelta,
    page_room: int | None,
) -> _Plan:
    """List the uploads of one account and choose the videos to read. Stores nothing.

    At most `page_room` pages of uploads are asked for (None: all that are needed)."""
    if channel is None:
        raise youtube.YouTubeError("This YouTube channel no longer exists.")
    if not channel.uploads:
        # Never read as "no videos": that would empty the stored list on an odd reply.
        raise youtube.YouTubeError("YouTube did not say where this channel's videos are.")
    known = {
        row["platform_id"]: row
        for row in conn.execute(
            "SELECT platform_id, published_at, synced_at FROM videos "
            "WHERE user_id = viewflare_user_id() AND account_id = %s AND removed_at IS NULL "
            "ORDER BY published_at DESC, id",
            (account["id"],),
        )
    }
    whole = _older_than(account["videos_listed_at"], DAILY, now)
    listed: list[str] = []
    pages, token, cut = 0, None, False
    while True:
        ids, token = reader.uploads_page(channel.uploads, token)
        pages += 1
        listed += ids
        # A page with a video already known has every newer one before it.
        if not token or (not whole and any(i in known for i in ids)):
            break
        if page_room is not None and pages >= page_room:
            cut, whole = True, False  # a list cut short says nothing about what is gone
            break
    followed = {row["platform_id"] for row in comment_window(conn, account["id"])}
    if account["channel_id"] in features.disabled_channels(conn, "comments_to_answer"):
        followed = set()
    gone = sorted(known.keys() - set(listed)) if whole else []
    due = [i for i in listed if i not in known]
    spare = []
    for video_id, row in known.items():
        if video_id in gone:
            continue
        age = now - datetime.fromisoformat(row["published_at"])
        often = age.total_seconds() < history.HOURLY_AGE or video_id in followed
        # Every automatic run reads those; a refresh asked by the user reuses recent figures.
        kept = timedelta(0) if often and max_age == DAILY else max_age
        if _older_than(row["synced_at"], kept, now):
            due.append(video_id)
        else:
            spare.append((row["synced_at"], video_id))
    return _Plan(account, channel.subscribers, due, spare, gone, whole, pages, cut)


def _plans(
    conn: Connection,
    accounts: list[Row],
    reader: youtube_reader.Reader,
    max_age: timedelta = DAILY,
) -> tuple[list[_Plan], dict[int, str], bool]:
    """The plan of each account, the error of those that could not be listed, and whether the
    user's limit left some account out.

    A user with a limit gets what fits in what is left of it: the videos listed first, those of
    the first accounts first."""
    room = limits.left(conn)
    if room is not None:
        if room <= 0:
            return [], {}, True
        room -= _batches(len(accounts))
    channels, error = reader.channels([account["platform_id"] for account in accounts])
    now = datetime.now(UTC)
    plans, errors, short = [], {}, False
    for account in accounts:
        if account["platform_id"] not in channels:
            errors[account["id"]] = error
            continue
        if room is not None and room <= 0:
            short = True
            break
        try:
            channel = channels[account["platform_id"]]
            # Half of the room at most for the list, so that some videos are read the same day.
            pages = None if room is None else max(1, room // 2)
            plans.append(_plan(conn, account, channel, reader, now, max_age, pages))
            if room is not None:
                room -= plans[-1].pages
        except youtube.YouTubeError as exc:
            errors[account["id"]] = str(exc)
    if room is not None:
        _fit(plans, max(0, room) * youtube.PAGE_SIZE)
    return plans, errors, short


def _fit(plans: list[_Plan], videos: int) -> None:
    """Keep at most this many videos to read. A list whose videos are not all read does not
    count as read, so that the others are found again."""
    for plan in plans:
        if len(plan.due) > videos:
            plan.due, plan.listed, plan.cut = plan.due[:videos], False, True
        videos -= len(plan.due)


def _spare(plans: list[_Plan]) -> list[str]:
    """The videos not due, in the order they take the free room of a call: longest unread
    first."""
    return [video_id for _, video_id in sorted(pair for plan in plans for pair in plan.spare)]


def channel_ids(conn: Connection) -> list[str]:
    """The YouTube channels this user's refresh will ask about."""
    return [account["platform_id"] for account in _accounts(conn)]


def wanted(conn: Connection, reader: youtube_reader.Reader) -> list[str]:
    """The videos this user's refresh will read, those that come for free included: what the
    worker asks of everybody before it reads them together."""
    plans, _, _ = _plans(conn, _accounts(conn), reader)
    return youtube_reader.filled([i for plan in plans for i in plan.due], _spare(plans))


def _has_older_video(conn: Connection, account_id: int, age: timedelta, now: datetime) -> bool:
    row = conn.execute(
        "SELECT min(synced_at) AS oldest FROM videos "
        "WHERE user_id = viewflare_user_id() AND account_id = %s AND removed_at IS NULL",
        (account_id,),
    ).fetchone()
    return row["oldest"] is not None and _older_than(row["oldest"], age, now)


def _store(
    conn: Connection,
    plan: _Plan,
    videos: list[youtube.YouTubeVideo],
    gone: list[str],
    error: str | None,
    keep_history: bool,
    keep_changes: bool,
) -> None:
    """Store the videos just read and add them to their history, in one transaction; then
    recompute the figures drawn from that history.

    Without `keep_history` (the channel switched "Stats history" off) no snapshot is stored.
    A title or thumbnail different from the stored one is recorded in the change log, unless
    `keep_changes` is off; a video not stored yet has nothing to differ from. With an `error`
    some videos could not be read: what was is kept, and the error is shown.
    """
    account_id = plan.account["id"]
    now = datetime.now(UTC).replace(microsecond=0)
    synced_at = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    found = changes.find_changes(changes.known_values(conn, account_id), videos)
    unsure = changes.read_long_ago(conn, account_id)
    read = [video.video_id for video in videos]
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
            changes.record(conn, account_id, found, synced_at, unsure)
        conn.execute(
            "UPDATE videos SET removed_at = coalesce(removed_at, %s) WHERE account_id = %s "
            "AND platform_id = ANY(%s::text[])",
            (synced_at, account_id, gone),
        )
        conn.execute(
            "DELETE FROM videos WHERE account_id = %s "
            "AND removed_at < %s::timestamptz - make_interval(days => %s)",
            (account_id, synced_at, REMOVED_KEPT_DAYS),
        )
        taken_at = int(now.timestamp())
        if keep_history:
            history.record_snapshots(conn, account_id, taken_at, read)
            history.thin_snapshots(conn, account_id, taken_at)
        conn.execute(
            "UPDATE accounts SET videos_synced_at = %s, videos_error = %s, subscribers = %s, "
            # A list only counts once every video it brought is stored.
            "videos_listed_at = coalesce(%s, videos_listed_at) WHERE id = %s",
            (
                synced_at,
                error,
                plan.subscribers,
                synced_at if plan.listed and not error else None,
                account_id,
            ),
        )
    if keep_history:
        history.update_metrics(conn, account_id, taken_at, read, daily=True)


def _set_error(conn: Connection, account_id: int, message: str) -> None:
    with transaction(conn):
        conn.execute("UPDATE accounts SET videos_error = %s WHERE id = %s", (message, account_id))


def refresh_cost(conn: Connection) -> tuple[int, int]:
    """About how many quota units a user's refresh takes: at each run, and once a day more.
    Comments are left out: they are only read when their count changes."""
    accounts = _accounts(conn)
    recent_after = datetime.now(UTC) - timedelta(seconds=history.HOURLY_AGE)
    recent = daily = 0
    for account in accounts:
        row = conn.execute(
            "SELECT count(*) AS videos, count(*) FILTER (WHERE published_at > %s) AS recent "
            "FROM videos WHERE user_id = viewflare_user_id() AND account_id = %s "
            "AND removed_at IS NULL",
            (recent_after, account["id"]),
        ).fetchone()
        recent += row["recent"]
        # The whole uploads list, and the older videos.
        daily += _batches(row["videos"]) + _batches(row["videos"] - row["recent"])
    # The channels together, one uploads page each, then the recent videos together.
    run = _batches(len(accounts)) + len(accounts) + max(_batches(recent), bool(accounts))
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
    return run + 2 * scheduled, daily


def refresh_youtube_videos(
    conn: Connection,
    api_key: str,
    budget: int = REFRESH_BUDGET,
    shared: youtube_reader.Reader | None = None,
    max_age: timedelta = DAILY,
    *,
    account_id: int | None = None,
) -> RefreshResult:
    """Read the videos of every active YouTube account and store their public stats.

    A channel that switched off "Video stats" is skipped: no call is made for it. `shared` is
    a reader that other users, or the comments, use too.

    `max_age` is how old the figures kept may be: a day for the older videos of the automatic
    refresh. With less, asked by the user, only videos read longer ago are read again, and an
    account whose videos were all read within it is not read at all.

    An account that fails keeps its last videos and records the error; the others go on.
    Once `budget` units are spent today, the remaining calls wait for the next day.
    Raises RefreshRunning when another refresh has not finished yet.
    """
    result = RefreshResult()
    if not switch.network_on(conn, "youtube"):
        return result
    calls = shared or reader(conn, api_key, budget)
    with update_lock(conn) as taken:
        if not taken:
            raise RefreshRunning("Videos are already refreshing. Wait for it to finish.")
        accounts = _accounts(conn, account_id)
        if accounts and limits.paused(conn):
            result.paused = True
            return result
        now = datetime.now(UTC)
        stale = accounts
        if max_age < DAILY:
            stale = [
                account
                for account in accounts
                if account["videos_error"]
                or _older_than(account["videos_synced_at"], max_age, now)
                or _has_older_video(conn, account["id"], max_age, now)
            ]
        result.refreshed = len(accounts) - len(stale)
        no_history = features.disabled_channels(conn, "stats_history")
        no_changes = features.disabled_channels(conn, changes.FEATURE)
        plans, errors, result.paused = _plans(conn, stale, calls, max_age)
        due = [video_id for plan in plans for video_id in plan.due]
        # Before the videos are read: an account erased meanwhile leaves no count behind.
        charge(conn, _batches(len(stale)) + sum(plan.pages for plan in plans) + _batches(len(due)))
        answers, error = calls.videos(due, _spare(plans))
        for plan in plans:
            asked = [*plan.due, *(video_id for _, video_id in plan.spare)]
            videos = [answers[i] for i in asked if answers.get(i) is not None]
            gone = plan.gone + [i for i in asked if i in answers and answers[i] is None]
            missed = error if any(i not in answers for i in plan.due) else None
            result.paused |= plan.cut
            if missed and limits.hidden(conn, missed):
                result.paused, plan.listed, missed = True, False, None
                if not videos and not gone:
                    continue
            if plan.cut and not videos and not gone:  # left for another day
                continue
            if missed and not videos and not gone:  # nothing was read
                errors[plan.account["id"]] = missed
                continue
            _store(
                conn,
                plan,
                videos,
                gone,
                missed,
                plan.account["channel_id"] not in no_history,
                plan.account["channel_id"] not in no_changes,
            )
            if missed:
                result.errors.append(missed)
            else:
                result.refreshed += 1
        for account_id, message in errors.items():
            if limits.hidden(conn, message):
                result.paused = True
                continue
            _set_error(conn, account_id, message)
            result.errors.append(message)
    return result
