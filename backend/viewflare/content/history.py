"""Video history: a snapshot of every counter at each refresh, and what it tells.

Times in `video_snapshots` are Unix seconds. Each refresh of an account stores one snapshot
per video, thins the old ones, then recomputes the figures the Videos table shows.
"""

from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict
from datetime import datetime
from statistics import quantiles

from viewflare.core.db import Connection, transaction

HOUR = 3600
DAY = 24 * HOUR

# Shorts can last up to 3 minutes. YouTube says what a video is (`videos.format`, through
# Google); until it does, length decides.
SHORT_MAX_SECONDS = 180
# The same rule as `is_short`, for queries: NULL when neither is known.
IS_SHORT_SQL = f"coalesce(videos.format = 'short', videos.duration_seconds <= {SHORT_MAX_SECONDS})"

# Every snapshot is kept this long, and during a video's first week of life, so launches can
# be compared hour by hour. Anything else is thinned to the last snapshot of each day (UTC).
FULL_DETAIL = 7 * DAY

# "Views in the last 24 hours" is read between two snapshots surrounding that moment; further
# apart than this, it would be a guess.
MAX_GAP = 12 * HOUR
# Figures about "now" are hidden once the last snapshot is older than this.
STALE_AFTER = 6 * HOUR

# A YouTube video younger than this is read every hour, an older one once a day. From ten days
# on, the score accepts a day of difference in age (AGE_TOLERANCE), and launches, the sinking
# list and the hourly history all concern the first week.
HOURLY_AGE = 10 * DAY
# A video read once a day: how old its figures may be, and how far apart two of its snapshots,
# for them to still speak of "now" and of "the last 24 hours".
DAILY_STALE_AFTER = 26 * HOUR
# A video read from this age may next be read a day later: its figures stay good meanwhile.
DAILY_FROM = HOURLY_AGE - STALE_AFTER

# Rising: the last 24 hours brought at least this many times the video's earlier daily
# average, and at least this many views, so tiny counts do not light up.
RISING_FACTOR = 2.0
RISING_MIN_VIEWS = 25
RISING_MIN_AGE = 2 * DAY

# Score: a video's views against the median of similar videos of the same account when they
# were the same age, give or take 10% (at least an hour).
SCORE_MIN_PEERS = 5
# The usual is taken from the latest videos of the format: old, smaller ones would keep it too
# low as a channel grows.
SCORE_PEERS = 10
# Far above or far below the usual: this many times its median, and outside the middle half.
STRONG_SHARE = 1.5
SLOW_SHARE = 0.6
AGE_TOLERANCE = 0.10


def epoch(iso: str) -> int:
    """Unix seconds of an ISO 8601 date such as 2026-12-05T10:00:00Z."""
    return int(datetime.fromisoformat(iso).timestamp())


def is_short(video_format: str | None, duration: int | None) -> bool | None:
    """Whether a video is a Short; None when neither YouTube nor its length says."""
    if video_format is not None:
        return video_format == "short"
    return None if duration is None else duration <= SHORT_MAX_SECONDS


def read_daily(published: int, synced: int) -> bool:
    """Whether a YouTube video read at `synced` may wait a day for its next reading."""
    return synced - published >= DAILY_FROM


def stale_after(published: int, synced: int) -> int:
    """How old the figures of a YouTube video read at `synced` may be before they say nothing
    of today."""
    return DAILY_STALE_AFTER if read_daily(published, synced) else STALE_AFTER


def record_snapshots(
    conn: Connection, account_id: int, taken_at: int, read: list[str] | None = None
) -> None:
    """Store the current counters of an account's listed videos, or of those just `read` (by
    platform ID) when only some were. Runs in the caller's transaction."""
    conn.execute(
        "INSERT INTO video_snapshots "
        "(video_id, taken_at, views, likes, comments, reach, shares, saves, avg_watch_seconds) "
        "SELECT id, %s::bigint, views, likes, comments, reach, shares, saves, avg_watch_seconds "
        "FROM videos WHERE account_id = %s AND removed_at IS NULL "
        "AND (%s::text[] IS NULL OR platform_id = ANY(%s::text[])) "
        "ON CONFLICT (video_id, taken_at) DO UPDATE SET views = excluded.views, "
        "likes = excluded.likes, comments = excluded.comments, reach = excluded.reach, "
        "shares = excluded.shares, saves = excluded.saves, "
        "avg_watch_seconds = excluded.avg_watch_seconds",
        (taken_at, account_id, read, read),
    )


def thin_snapshots(conn: Connection, account_id: int, now: int) -> None:
    """Keep one snapshot a day for what is older than a week and past a video's first week."""
    conn.execute(
        "DELETE FROM video_snapshots WHERE video_id IN "
        "(SELECT id FROM videos WHERE account_id = %(account)s) "
        "AND taken_at < %(now)s - %(detail)s "
        "AND taken_at > (SELECT floor(extract(epoch FROM published_at))::bigint + %(detail)s "
        "FROM videos WHERE videos.id = video_snapshots.video_id) "
        "AND EXISTS (SELECT 1 FROM video_snapshots AS later "
        "WHERE later.video_id = video_snapshots.video_id "
        "AND later.taken_at > video_snapshots.taken_at "
        # A range on taken_at, so the index stops at the end of the day.
        "AND later.taken_at < (video_snapshots.taken_at / %(day)s + 1) * %(day)s)",
        {"account": account_id, "now": now, "detail": FULL_DETAIL, "day": DAY},
    )


def views_gained(published: int, points: list[tuple[int, int]], daily: bool = False) -> int | None:
    """Views gained in the 24 hours before the newest of `points` (time, views), oldest first.

    None until the history reaches that far back. A video released within those 24 hours
    gained all its views in them. With `daily`, an older video's snapshots may be a day apart.
    """
    if not points:
        return None
    end, views = points[-1]
    start = end - DAY
    if published >= start:
        return views
    after = bisect_left(points, (start,))
    if points[after][0] == start:
        return views - points[after][1]
    if after == 0:
        return None
    (t0, v0), (t1, v1) = points[after - 1], points[after]
    if t1 - t0 > (DAILY_STALE_AFTER if daily and t1 - published >= HOURLY_AGE else MAX_GAP):
        return None
    return views - round(v0 + (v1 - v0) * (start - t0) / (t1 - t0))


def is_rising(age: int, views: int, gained: int | None) -> bool:
    """Whether the last 24 hours were far better than the video's usual day before them."""
    if gained is None or gained < RISING_MIN_VIEWS or age < RISING_MIN_AGE:
        return False
    usual = (views - gained) / ((age - DAY) / DAY)
    return gained >= RISING_FACTOR * usual


def _views_at_age(ages: list[int], views: list[int], age: int) -> int | None:
    """The views of the snapshot closest to `age`, or None if none is close enough."""
    index = bisect_left(ages, age)
    near = [i for i in (index - 1, index) if 0 <= i < len(ages)]
    if not near:
        return None
    best = min(near, key=lambda i: abs(ages[i] - age))
    if abs(ages[best] - age) > max(HOUR, age * AGE_TOLERANCE):
        return None
    return views[best]


def usual_range(values: list[float]) -> tuple[float, float, float]:
    """The lower quarter, median and upper quarter of what the other videos had."""
    low, middle, high = quantiles(values, n=4, method="inclusive")
    return low, middle, high


def stands_out(score: float, low: float | None, high: float | None) -> int:
    """1 for a video far above its usual, -1 far below, 0 within it. `score` is its views over
    the median; `low` and `high` are the quarters over the same median."""
    if score >= STRONG_SHARE and (high is None or score > high):
        return 1
    return -1 if score <= SLOW_SHARE and (low is None or score < low) else 0


def update_metrics(
    conn: Connection,
    account_id: int,
    now: int,
    read: list[str] | None = None,
    daily: bool = False,
) -> None:
    """Recompute each listed video's 24-hour gain, rising flag and score from its history.

    With `read` (platform IDs), only those videos were read at `now`: the others keep what was
    computed when they were. `daily` says older videos are only read once a day.

    Everything is computed before writing, so the database is locked only briefly.
    """
    listed = {
        row["id"]: (epoch(row["published_at"]), is_short(row["format"], row["duration_seconds"]))
        for row in conn.execute(
            "SELECT id, published_at, format, duration_seconds FROM videos "
            "WHERE account_id = %s AND removed_at IS NULL ORDER BY id",
            (account_id,),
        )
    }
    updated = set(listed)
    if read is not None:
        updated = {
            row["id"]
            for row in conn.execute(
                "SELECT id FROM videos WHERE account_id = %s AND platform_id = ANY(%s::text[])",
                (account_id, read),
            )
        }
    history: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for row in conn.execute(
        "SELECT video_snapshots.video_id, taken_at, video_snapshots.views FROM video_snapshots "
        "JOIN videos ON videos.id = video_snapshots.video_id "
        "WHERE videos.account_id = %s AND videos.removed_at IS NULL "
        "AND video_snapshots.views IS NOT NULL "
        "ORDER BY video_snapshots.video_id, taken_at",
        (account_id,),
    ):
        history[row["video_id"]].append((row["taken_at"], row["views"]))

    # Shorts and long videos grow very differently: each is compared with its own kind.
    kinds: dict[bool, list[tuple[int, list[int], list[int]]]] = defaultdict(list)
    for video_id, (published, short) in listed.items():
        points = history.get(video_id)
        if points and short is not None:
            kinds[short].append(
                (video_id, [t - published for t, _ in points], [v for _, v in points])
            )
    for found_kind in kinds.values():
        found_kind.sort(key=lambda entry: -listed[entry[0]][0])

    results = []
    for video_id, (published, short) in listed.items():
        if video_id not in updated:
            continue
        points = history.get(video_id, [])
        # A hidden count today leaves nothing to compare, whatever the past says.
        if not points or points[-1][0] != now:
            results.append((None, False, None, None, None, None, video_id))
            continue
        views = points[-1][1]
        age = now - published
        gained = views_gained(published, points, daily)
        score = peers = low = high = None
        if short is not None:
            others = [
                found
                for other_id, ages, counts in kinds[short]
                if other_id != video_id and (found := _views_at_age(ages, counts, age)) is not None
            ][:SCORE_PEERS]
            peers = len(others)
            if peers >= SCORE_MIN_PEERS:
                first, typical, third = usual_range(others)
                if typical > 0:
                    score = round(views / typical, 2)
                    low, high = round(first / typical, 2), round(third / typical, 2)
        results.append((gained, is_rising(age, views, gained), score, peers, low, high, video_id))
    with transaction(conn):
        conn.executemany(
            "UPDATE videos SET views_24h = %s, rising = %s, score = %s, score_peers = %s, "
            "score_low = %s, score_high = %s WHERE id = %s",
            results,
        )
