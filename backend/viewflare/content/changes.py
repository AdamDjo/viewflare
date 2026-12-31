"""Change log: every time the hourly video update sees a title or a thumbnail different from
the last known one, the change is recorded with the old and new value.

Nothing is fetched for this: the update already reads the title and the thumbnail of every
video, and `videos._store` compares them with what was stored. A video seen for the first
time has nothing to compare with, so it records nothing.

Each change is shown with the click-through rate (from the Studio metrics) before and after
it, over the same number of days on each side.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from viewflare.analytics import studio
from viewflare.content import history
from viewflare.core import features
from viewflare.core.db import Connection, Row
from viewflare.platforms import youtube

FEATURE = "change_log"
FIELDS = ("title", "thumbnail")
# Days compared on each side of a change, at most.
CTR_DAYS = 7
# Most changes the page lists per channel, newest first.
LIST_LIMIT = 30


def known_values(conn: Connection, account_id: int) -> dict[str, tuple[str, str | None]]:
    """The title and thumbnail now stored for each video of an account, by platform ID."""
    return {
        row["platform_id"]: (row["title"], row["thumbnail_url"])
        for row in conn.execute(
            "SELECT platform_id, title, thumbnail_url FROM videos WHERE account_id = %s",
            (account_id,),
        )
    }


def read_long_ago(conn: Connection, account_id: int) -> dict[str, str]:
    """When each video read once a day was last read, by platform ID: a change found now
    happened at any moment since."""
    return {
        row["platform_id"]: row["synced_at"]
        for row in conn.execute(
            "SELECT platform_id, published_at, synced_at FROM videos WHERE account_id = %s",
            (account_id,),
        )
        if history.read_daily(history.epoch(row["published_at"]), history.epoch(row["synced_at"]))
    }


def find_changes(
    known: dict[str, tuple[str, str | None]], fetched: list[youtube.YouTubeVideo]
) -> list[tuple[str, str, str, str]]:
    """(video platform ID, field, old value, new value) for each difference.

    A video not in `known` is new: no change. A missing thumbnail on either side is not a
    change either, since there is nothing to show.
    """
    found = []
    for video in fetched:
        if video.video_id not in known:
            continue
        title, thumbnail = known[video.video_id]
        if video.title != title:
            found.append((video.video_id, "title", title, video.title))
        if thumbnail and video.thumbnail_url and video.thumbnail_url != thumbnail:
            found.append((video.video_id, "thumbnail", thumbnail, video.thumbnail_url))
    return found


def record(
    conn: Connection,
    account_id: int,
    found: list[tuple[str, str, str, str]],
    detected_at: str,
    seen_before_at: dict[str, str],
) -> None:
    """Store the changes. Runs in the caller's transaction, after the videos are stored.
    `seen_before_at` is what `read_long_ago` said before."""
    conn.executemany(
        "INSERT INTO video_changes "
        "(video_id, field, old_value, new_value, detected_at, seen_before_at) "
        "SELECT id, %s, %s, %s, %s, %s FROM videos WHERE account_id = %s AND platform_id = %s",
        [
            (field, old, new, detected_at, seen_before_at.get(video), account_id, video)
            for video, field, old, new in found
        ],
    )


def _first_day(change: Row) -> date:
    """The first day a change may have happened on."""
    moment = change["seen_before_at"] or change["detected_at"]
    return datetime.fromisoformat(moment).date()


def ctr_around(
    days: dict[date, tuple[int, float]],
    change_day: date,
    after_limit: date | None = None,
    before_limit: date | None = None,
    first_day: date | None = None,
) -> dict:
    """Click-through rate before and after a change, from daily (impressions, clicks).

    The day of the change is left out, since the change happened somewhere inside it; with
    `first_day`, so is every day from that one, the change being known only that closely. Each
    side takes the days closest to the change, as many as both sides have, up to CTR_DAYS.
    `before_limit` and `after_limit` are days of other changes of the same video: the
    comparison stops before them, and leaves them out like the day of the change itself.
    """
    first_day = first_day or change_day
    earliest = max(
        first_day - timedelta(days=CTR_DAYS),
        before_limit + timedelta(days=1) if before_limit else date.min,
    )
    latest = min(
        change_day + timedelta(days=CTR_DAYS),
        after_limit - timedelta(days=1) if after_limit else date.max,
    )
    before = sorted(d for d in days if earliest <= d < first_day)
    after = sorted(d for d in days if change_day < d <= latest)
    count = min(len(before), len(after))
    if count == 0:
        return {"status": "not_enough_data", "before": None, "after": None, "days": 0}
    sides = []
    for chosen in (before[-count:], after[:count]):
        impressions = sum(days[d][0] for d in chosen)
        if impressions <= 0:
            return {"status": "not_enough_data", "before": None, "after": None, "days": 0}
        sides.append(sum(days[d][1] for d in chosen) / impressions)
    return {"status": "ok", "before": sides[0], "after": sides[1], "days": count}


def _reach_days(
    conn: Connection, account_id: int, video_platform_id: str
) -> dict[date, tuple[int, float]]:
    """The daily impressions and clicks of a video. Google writes days as 20261201."""
    days = {}
    for row in conn.execute(
        "SELECT day, impressions, clicks FROM video_reach_days "
        "WHERE account_id = %s AND video_platform_id = %s",
        (account_id, video_platform_id),
    ):
        try:
            days[date.fromisoformat(row["day"])] = (row["impressions"], row["clicks"])
        except ValueError:
            continue
    return days


def list_by_channel(conn: Connection, video_id: int | None = None) -> list[dict]:
    """Every active channel that keeps the change log on, with its latest changes, or with
    those of one video."""
    off = features.disabled_channels(conn, FEATURE)
    studio_off = features.disabled_channels(conn, "studio_metrics")
    connected = studio.connection_states(conn)
    channels: dict[int, dict] = {}
    accounts = conn.execute(
        "SELECT accounts.id, channels.id AS channel_id, channels.name FROM accounts "
        "JOIN channels ON channels.id = accounts.channel_id "
        "WHERE accounts.user_id = viewflare_user_id() AND accounts.platform = 'youtube' "
        "AND accounts.platform_id IS NOT NULL "
        "AND accounts.archived_at IS NULL AND channels.archived_at IS NULL "
        "ORDER BY channels.created_at, channels.id, accounts.id"
    ).fetchall()
    for account in accounts:
        if account["channel_id"] in off:
            continue
        channel = channels.setdefault(
            account["channel_id"],
            {"id": account["channel_id"], "name": account["name"], "changes": []},
        )
        has_studio = account["id"] in connected and account["channel_id"] not in studio_off
        for row in conn.execute(
            "SELECT c.id, c.field, c.old_value, c.new_value, c.detected_at, c.seen_before_at, "
            "v.platform_id, v.id AS video_id, v.title "
            "FROM video_changes c JOIN videos v ON v.id = c.video_id "
            "WHERE v.account_id = %s AND (%s::bigint IS NULL OR v.id = %s) "
            "ORDER BY c.detected_at DESC, c.id DESC LIMIT %s",
            (account["id"], video_id, video_id, LIST_LIMIT),
        ):
            if has_studio:
                same_video = conn.execute(
                    "SELECT detected_at, seen_before_at FROM video_changes WHERE video_id = "
                    "(SELECT id FROM videos WHERE account_id = %s AND platform_id = %s)",
                    (account["id"], row["platform_id"]),
                ).fetchall()
                detected = [date.fromisoformat(other["detected_at"][:10]) for other in same_video]
                day = date.fromisoformat(row["detected_at"][:10])
                ctr = ctr_around(
                    _reach_days(conn, account["id"], row["platform_id"]),
                    day,
                    after_limit=min(
                        (
                            _first_day(o)
                            for o, d in zip(same_video, detected, strict=True)
                            if d > day
                        ),
                        default=None,
                    ),
                    before_limit=max((d for d in detected if d < day), default=None),
                    first_day=_first_day(row),
                )
            else:
                ctr = {"status": "no_studio", "before": None, "after": None, "days": 0}
            channel["changes"].append(
                {
                    "id": row["id"],
                    "field": row["field"],
                    "old_value": row["old_value"],
                    "new_value": row["new_value"],
                    "detected_at": row["detected_at"],
                    "video_id": row["video_id"],
                    "video_title": row["title"],
                    "video_url": f"https://www.youtube.com/watch?v={row['platform_id']}",
                    "ctr": ctr,
                }
            )
    for channel in channels.values():  # accounts of one channel are merged: re-sort
        channel["changes"].sort(key=lambda c: (c["detected_at"], c["id"]), reverse=True)
        del channel["changes"][LIST_LIMIT:]
    # For one video, a channel with the log on is listed even without a change: absent means off.
    return [c for c in channels.values() if c["changes"] or video_id is not None]
