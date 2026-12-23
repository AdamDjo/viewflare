"""Video history: a snapshot of every counter at each refresh, and what it tells.

Times in `video_snapshots` are Unix seconds. Each refresh of an account stores one snapshot
per video, thins the old ones, then recomputes the figures the Videos table shows.
"""

from __future__ import annotations

import sqlite3
from bisect import bisect_left
from collections import defaultdict
from datetime import datetime
from statistics import median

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

# Rising: the last 24 hours brought at least this many times the video's earlier daily
# average, and at least this many views, so tiny counts do not light up.
RISING_FACTOR = 2.0
RISING_MIN_VIEWS = 25
RISING_MIN_AGE = 2 * DAY

# Score: a video's views against the median of similar videos of the same account when they
# were the same age, give or take 10% (at least an hour).
SCORE_MIN_PEERS = 3
AGE_TOLERANCE = 0.10

TREND_SPAN = 7 * DAY
TREND_MIN_SPAN = 3 * HOUR
TREND_POINTS = 28


def epoch(iso: str) -> int:
    """Unix seconds of an ISO 8601 date such as 2026-12-05T10:00:00Z."""
    return int(datetime.fromisoformat(iso).timestamp())


def is_short(video_format: str | None, duration: int | None) -> bool | None:
    """Whether a video is a Short; None when neither YouTube nor its length says."""
    if video_format is not None:
        return video_format == "short"
    return None if duration is None else duration <= SHORT_MAX_SECONDS


def record_snapshots(conn: sqlite3.Connection, account_id: int, taken_at: int) -> None:
    """Store the current counters of an account's listed videos. Runs in the caller's
    transaction."""
    conn.execute(
        "INSERT OR REPLACE INTO video_snapshots (video_id, taken_at, views, likes, comments) "
        "SELECT id, ?, views, likes, comments FROM videos "
        "WHERE account_id = ? AND removed_at IS NULL",
        (taken_at, account_id),
    )


def thin_snapshots(conn: sqlite3.Connection, account_id: int, now: int) -> None:
    """Keep one snapshot a day for what is older than a week and past a video's first week."""
    conn.execute(
        "DELETE FROM video_snapshots WHERE video_id IN "
        "(SELECT id FROM videos WHERE account_id = :account) "
        "AND taken_at < :now - :detail "
        "AND taken_at > (SELECT CAST(strftime('%s', published_at) AS INTEGER) + :detail "
        "FROM videos WHERE videos.id = video_snapshots.video_id) "
        "AND EXISTS (SELECT 1 FROM video_snapshots AS later "
        "WHERE later.video_id = video_snapshots.video_id "
        "AND later.taken_at > video_snapshots.taken_at "
        # A range on taken_at, so the index stops at the end of the day.
        "AND later.taken_at < (video_snapshots.taken_at / :day + 1) * :day)",
        {"account": account_id, "now": now, "detail": FULL_DETAIL, "day": DAY},
    )


def views_gained(published: int, points: list[tuple[int, int]]) -> int | None:
    """Views gained in the 24 hours before the newest of `points` (time, views), oldest first.

    None until the history reaches that far back. A video released within those 24 hours
    gained all its views in them.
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
    if t1 - t0 > MAX_GAP:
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


def update_metrics(conn: sqlite3.Connection, account_id: int, now: int) -> None:
    """Recompute each listed video's 24-hour gain, rising flag and score from its history.

    Everything is computed before writing, so the database is locked only briefly.
    """
    listed = {
        row["id"]: (epoch(row["published_at"]), is_short(row["format"], row["duration_seconds"]))
        for row in conn.execute(
            "SELECT id, published_at, format, duration_seconds FROM videos "
            "WHERE account_id = ? AND removed_at IS NULL",
            (account_id,),
        )
    }
    history: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for row in conn.execute(
        "SELECT video_snapshots.video_id, taken_at, video_snapshots.views FROM video_snapshots "
        "JOIN videos ON videos.id = video_snapshots.video_id "
        "WHERE videos.account_id = ? AND videos.removed_at IS NULL "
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

    results = []
    for video_id, (published, short) in listed.items():
        points = history.get(video_id, [])
        # A hidden count today leaves nothing to compare, whatever the past says.
        if not points or points[-1][0] != now:
            results.append((None, False, None, None, video_id))
            continue
        views = points[-1][1]
        age = now - published
        gained = views_gained(published, points)
        score = peers = None
        if short is not None:
            others = [
                found
                for other_id, ages, counts in kinds[short]
                if other_id != video_id and (found := _views_at_age(ages, counts, age)) is not None
            ]
            peers = len(others)
            if peers >= SCORE_MIN_PEERS and (typical := median(others)) > 0:
                score = round(views / typical, 2)
        results.append((gained, is_rising(age, views, gained), score, peers, video_id))
    with conn:
        conn.executemany(
            "UPDATE videos SET views_24h = ?, rising = ?, score = ?, score_peers = ? WHERE id = ?",
            results,
        )


def trends(conn: sqlite3.Connection, video_ids: list[int], now: int) -> dict[int, list[list[int]]]:
    """For each video, up to about TREND_POINTS [time, views] pairs over the last week.

    A video whose history there spans less than TREND_MIN_SPAN gets an empty list.
    """
    marks = ",".join("?" * len(video_ids)) or "NULL"
    series: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for row in conn.execute(
        f"SELECT video_id, taken_at, views FROM video_snapshots WHERE video_id IN ({marks}) "
        "AND taken_at >= ? AND views IS NOT NULL ORDER BY video_id, taken_at",
        (*video_ids, now - TREND_SPAN),
    ):
        series[row["video_id"]].append((row["taken_at"], row["views"]))

    found: dict[int, list[list[int]]] = {}
    for video_id in video_ids:
        points = series.get(video_id, [])
        span = points[-1][0] - points[0][0] if points else 0
        if span < TREND_MIN_SPAN:
            found[video_id] = []
            continue
        step = max(1, span // TREND_POINTS)
        # The last point of each time slice, plus the very first one.
        slices = {(t - points[0][0]) // step: (t, views) for t, views in points[1:]}
        found[video_id] = [list(point) for point in [points[0], *slices.values()]]
    return found
