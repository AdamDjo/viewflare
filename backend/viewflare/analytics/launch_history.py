"""The first 24 hours of videos ViewFlare did not watch hour by hour, for the launch alert.

The YouTube Analytics API gives views per video and per day, in Pacific time. For each older
video without hourly launch history, the views of its release day and of the day after are
fetched once (read-only, through the Google connection), and its first 24 hours are estimated
from them. Daily figures say nothing about 6 or 12 hours: only hourly history counts there.

Switched per channel with "Launch alert". Each connection is asked at most every
`studio.SYNC_EVERY`, and only while videos are waiting for their days.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from viewflare.analytics import launches, studio
from viewflare.content import history
from viewflare.content.history import DAY
from viewflare.core import features, switch
from viewflare.core.config import Settings
from viewflare.core.db import Connection, transaction
from viewflare.core.vault import VaultError
from viewflare.platforms import google

# Google counts days in Pacific time, daylight saving included.
PACIFIC = ZoneInfo("America/Los_Angeles")
# Google's figures arrive two to three days late and can be revised: a day younger than this
# is not asked for.
SETTLE_DAYS = 4
# Only the latest videos can weigh in an average (`launches.RECENT_PEERS` per channel and
# format); twice that leaves room for the ones Google gives no figure for.
RECENT_VIDEOS = 2 * launches.RECENT_PEERS
# One query covers videos released close together, so it does not list years of days.
BATCH = 50
SPAN_DAYS = 31
# Days asked after the last launch of a query: a row there shows the launch days were delivered.
LOOK_AHEAD = 7
PAGE = 200

log = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _day(published: int) -> date:
    return datetime.fromtimestamp(published, PACIFIC).date()


def _midnight(day: date) -> int:
    """When a Pacific day starts, in Unix seconds."""
    return int(datetime(day.year, day.month, day.day, tzinfo=PACIFIC).timestamp())


def estimate(published: int, release_views: int | None, next_views: int | None) -> int | None:
    """About how many views a video had 24 hours after `published`; None when unknown.

    This is an estimate: the whole release day, plus the share of the next day that completes
    24 hours, as if that day's views came evenly. Views of a launch mostly come early, so the
    real figure tends to be higher: a low reference errs towards fewer "below usual" alerts.
    """
    if release_views is None:
        return None
    day = _day(published)
    after = day + timedelta(days=1)
    covered = _midnight(after) - published
    remaining = DAY - covered
    if remaining <= 0:  # released at the start of the 25-hour day of autumn
        return release_views * DAY // covered
    if next_views is None:
        return None
    length = _midnight(after + timedelta(days=1)) - _midnight(after)
    return release_views + next_views * remaining // length


def estimates(conn: Connection) -> dict[int, int]:
    """The estimated first 24 hours of the videos whose days are stored, by video ID."""
    found = {}
    for row in conn.execute(
        "SELECT d.*, v.published_at FROM launch_history_days d JOIN videos v ON v.id = d.video_id "
        "WHERE d.user_id = viewflare_user_id() "
        "ORDER BY d.video_id"
    ):
        if history.epoch(row["published_at"]) != row["published"]:
            continue  # released again at another time: these are the wrong days
        value = estimate(row["published"], row["release_day_views"], row["next_day_views"])
        if value is not None:
            found[row["video_id"]] = value
    return found


# --- Fetching ----------------------------------------------------------------------------


@dataclass
class _Video:
    id: int
    platform_id: str
    published: int
    is_short: bool
    # [(Unix seconds, views)] of its first days, oldest first.
    points: list[tuple[int, int]] = field(default_factory=list)


def _videos(conn: Connection, account_id: int) -> list[_Video]:
    """The listed videos of an account, with the hourly history of their first days."""
    found = {
        row["id"]: _Video(
            row["id"],
            row["platform_id"],
            history.epoch(row["published_at"]),
            bool(history.is_short(row["format"], row["duration_seconds"])),
        )
        for row in conn.execute(
            "SELECT id, platform_id, published_at, format, duration_seconds FROM videos "
            "WHERE account_id = %s AND removed_at IS NULL ORDER BY id",
            (account_id,),
        )
    }
    for row in conn.execute(
        "SELECT s.video_id, s.taken_at, s.views FROM video_snapshots s "
        "JOIN videos v ON v.id = s.video_id "
        "WHERE v.account_id = %s AND v.removed_at IS NULL AND s.views IS NOT NULL "
        "AND s.taken_at <= floor(extract(epoch FROM v.published_at))::bigint + %s "
        "ORDER BY s.video_id, s.taken_at",
        (account_id, launches.MAX_AGE),
    ):
        found[row["video_id"]].points.append((row["taken_at"], row["views"]))
    return list(found.values())


def fetch_days(token: str, video_ids: list[str], start: date, end: date) -> dict:
    """Views by (video ID, day). A day without views has no entry."""
    found: dict[tuple[str, date], int] = {}
    first = 1
    while True:
        params = {
            "ids": "channel==MINE",
            "startDate": start.isoformat(),
            "endDate": end.isoformat(),
            "dimensions": "video,day",
            "filters": "video==" + ",".join(video_ids),
            "metrics": "views",
            "sort": "day,video",
            "maxResults": PAGE,
            "startIndex": first,
        }
        data = google._json("GET", f"{google.ANALYTICS_URL}?{urlencode(params)}", token=token)
        rows = data.get("rows") or []
        for row in rows:
            try:
                video, day, views = row
                found[str(video), date.fromisoformat(day)] = int(views)
            except (TypeError, ValueError):
                continue  # one odd row must not hide the others
        if len(rows) < PAGE:
            return found
        first += PAGE


def _waiting(conn: Connection, account_id: int, now: int) -> list[_Video]:
    """The videos of an account whose launch days are still to be asked, oldest first."""
    stored = dict(
        conn.execute(
            "SELECT video_id, published FROM launch_history_days WHERE account_id = %s",
            (account_id,),
        ).fetchall()
    )
    latest = _day(now) - timedelta(days=SETTLE_DAYS)
    counts: dict[bool, int] = {}
    waiting = []
    for video in sorted(_videos(conn, account_id), key=lambda v: -v.published):
        counts[video.is_short] = counts.get(video.is_short, 0) + 1
        if (
            counts[video.is_short] <= RECENT_VIDEOS
            and _day(video.published) + timedelta(days=1) <= latest
            and stored.get(video.id) != video.published
            and launches.views_at(video, launches.MEASURE_AGE) is None
        ):
            waiting.append(video)
    return waiting[::-1]


def _batches(videos: list) -> list[list]:
    batches: list[list] = []
    for video in videos:
        batch = batches[-1] if batches else None
        if (
            batch is None
            or len(batch) == BATCH
            or (_day(video.published) - _day(batch[0].published)).days > SPAN_DAYS
        ):
            batches.append([video])
        else:
            batch.append(video)
    return batches


def _fetch_batch(conn: Connection, token: str, account_id: int, batch: list) -> None:
    """Store the launch days Google has delivered; the other videos are asked again later."""
    yesterday = _day(int(_now().timestamp())) - timedelta(days=1)
    start = _day(batch[0].published)
    end = min(_day(batch[-1].published) + timedelta(days=1 + LOOK_AHEAD), yesterday)
    views = fetch_days(token, [video.platform_id for video in batch], start, end)
    # Google answers up to the last day it has; an empty answer says nothing at all.
    delivered = max((day for _, day in views), default=None)
    if delivered is None:
        return
    rows = []
    for video in batch:
        release_day = _day(video.published)
        next_day = release_day + timedelta(days=1)
        if delivered <= next_day:
            continue  # the next day may still be incomplete: never stored as final
        after = views.get((video.platform_id, next_day))
        if after is None and any(
            day > next_day for found, day in views if found == video.platform_id
        ):
            after = 0  # Google has later days of this video: no row means no views
        released = views.get((video.platform_id, release_day))
        rows.append((video.id, account_id, video.published, released, after))
    with transaction(conn):
        conn.executemany(
            "INSERT INTO launch_history_days (video_id, account_id, published, "
            "release_day_views, next_day_views) VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT (video_id) DO UPDATE SET account_id = excluded.account_id, "
            "published = excluded.published, release_day_views = excluded.release_day_views, "
            "next_day_views = excluded.next_day_views",
            rows,
        )


def sync_account(conn: Connection, settings: Settings, account_id: int) -> None:
    """Ask the launch days still missing for one account. Raises google.GoogleError."""
    vault = studio._require_configured(settings)
    waiting = _waiting(conn, account_id, int(_now().timestamp()))
    if not waiting:
        return
    row = conn.execute(
        "SELECT * FROM google_connections WHERE account_id = %s", (account_id,)
    ).fetchone()
    if row is None:
        return
    token = studio._access_token(conn, settings, vault, row)
    for batch in _batches(waiting):
        _fetch_batch(conn, token, account_id, batch)


def _record(conn: Connection, account_id: int, error: str | None) -> None:
    with transaction(conn):
        conn.execute(
            "INSERT INTO launch_history_syncs (account_id, synced_at, error) VALUES (%s, %s, %s) "
            "ON CONFLICT (account_id) DO UPDATE SET error = excluded.error, "
            "synced_at = coalesce(excluded.synced_at, launch_history_syncs.synced_at)",
            (account_id, None if error else _iso(_now()), error),
        )


def sync_all(conn: Connection, settings: Settings, *, force: bool = False) -> list[str]:
    """Sync every connected, active account whose channel keeps "Launch alert" on.

    Returns the error messages of the accounts that failed; the others go on. Without
    `force`, an account synced less than SYNC_EVERY ago is left alone.
    """
    if not switch.network_on(conn, "youtube"):
        return []
    if not settings.google_configured:
        return []
    off = features.disabled_channels(conn, launches.FEATURE)
    due_before = _iso(_now() - studio.SYNC_EVERY)
    due = [
        row["id"]
        for row in conn.execute(
            "SELECT accounts.id, accounts.channel_id, g.needs_reconnect, s.synced_at "
            "FROM google_connections g JOIN accounts ON accounts.id = g.account_id "
            "JOIN channels ON channels.id = accounts.channel_id "
            "LEFT JOIN launch_history_syncs s ON s.account_id = g.account_id "
            "WHERE accounts.user_id = viewflare_user_id() AND accounts.archived_at IS NULL "
            "AND channels.archived_at IS NULL "
            "ORDER BY accounts.id"
        ).fetchall()
        if row["channel_id"] not in off
        and not row["needs_reconnect"]
        and (force or not row["synced_at"] or row["synced_at"] <= due_before)
    ]
    errors: list[str] = []
    for account_id in due:
        try:
            sync_account(conn, settings, account_id)
        except (google.GoogleError, VaultError, studio.StudioError) as exc:
            message = str(exc)
            if isinstance(exc, google.GoogleError) and exc.needs_reconnect:
                with transaction(conn):
                    conn.execute(
                        "UPDATE google_connections SET needs_reconnect = true WHERE "
                        "account_id = %s",
                        (account_id,),
                    )
                message = "Google no longer accepts this connection. Connect again."
        except Exception as exc:  # one account must never stop the others
            log.exception("Launch history sync failed")
            message = f"Unexpected error ({type(exc).__name__}). See the ViewFlare logs."
        else:
            _record(conn, account_id, None)
            continue
        _record(conn, account_id, message)
        errors.append(message)
    return errors
