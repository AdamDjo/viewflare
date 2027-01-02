"""Channel analytics: the channel's figures per day, split by format (Shorts, videos, live),
and the format YouTube gives each video, from the YouTube Analytics API.

Read-only, through the Google connection made for Studio metrics, and switched with it. The
first sync reads the last `BACKFILL_DAYS` days (and again until Google answers with some);
later ones read again the last `REFRESH_DAYS` days before the previous sync, because
Google's figures arrive one to two days late and can be revised. Each connection is synced
at most every `studio.SYNC_EVERY`.

The `creatorContentType` dimension goes with `day` and with `video` in one query each.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlencode

from viewflare.analytics import studio, verdict
from viewflare.core import features, switch
from viewflare.core.config import Settings
from viewflare.core.db import Connection, lock, transaction
from viewflare.core.vault import VaultError
from viewflare.platforms import google

FEATURE = "studio_metrics"
BACKFILL_DAYS = 90
REFRESH_DAYS = 10
FIRST_FORMAT_DAY = "2019-01-01"  # Google has no `creatorContentType` before this day
VIDEO_BATCH = 200  # the API's page limit for the video dimension

# API name and our column, in the order both are requested and stored.
METRICS = {
    "views": "views",
    "engagedViews": "engaged_views",
    "estimatedMinutesWatched": "watch_minutes",
    "averageViewPercentage": "avg_view_percentage",
    "subscribersGained": "subscribers_gained",
    "subscribersLost": "subscribers_lost",
    "shares": "shares",
}
FLOATS = {"watch_minutes", "avg_view_percentage"}
# The API answers `videoOnDemand` where its documentation says `VIDEO_ON_DEMAND`: both are
# read, ignoring case and underscores.
VIDEO_FORMATS = {"shorts": "short", "videoondemand": "video", "livestream": "live"}
# What Google ties to no format (days with only a subscriber gained or lost) is kept too, so
# that totals over all formats stay right.
DAY_FORMATS = VIDEO_FORMATS | {"creatorcontenttypeunspecified": "other", "unspecified": "other"}

log = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _format(code: object) -> str:
    plain = str(code).replace("_", "").lower()
    return DAY_FORMATS.get(plain, plain)


def _report(token: str, params: dict) -> list:
    params = {"ids": "channel==MINE", **params}
    data = google._json("GET", f"{google.ANALYTICS_URL}?{urlencode(params)}", token=token)
    return data.get("rows") or []


# --- Reading -----------------------------------------------------------------------------


def _last_day(conn: Connection, account_id: int) -> str:
    """The last day Google had figures for when this account was last synced. A day without
    activity has no row, so the account's own last row can be older: the days Google answered
    any account with, at that date or before, were available to this one too."""
    return conn.execute(
        "SELECT MAX(d.day) FROM channel_analytics_days d "
        "LEFT JOIN channel_analytics_syncs s ON s.account_id = d.account_id "
        "WHERE d.account_id = %s OR (s.synced_at AT TIME ZONE 'UTC')::date <= ("
        "SELECT (synced_at AT TIME ZONE 'UTC')::date FROM channel_analytics_syncs WHERE "
        "account_id = %s)",
        (account_id, account_id),
    ).fetchone()[0]


def window(
    conn: Connection, account_ids: list[int], days: int
) -> tuple[date, date, date, date] | None:
    """The two periods of `days` days these accounts have figures for: the first day of their
    history, the first day of the earlier period, and the first and last day of the later one.
    None unless every one of these accounts has figures from Google.
    """
    if not account_ids:
        return None
    marks = ", ".join(["%s"] * len(account_ids))
    firsts = conn.execute(
        "SELECT MIN(day) FROM channel_analytics_days "
        f"WHERE account_id IN ({marks}) GROUP BY account_id",
        account_ids,
    ).fetchall()
    if len(firsts) != len(account_ids):
        return None
    first = date.fromisoformat(max(row[0] for row in firsts))
    end = date.fromisoformat(min(_last_day(conn, account) for account in account_ids))
    start = end - timedelta(days=days - 1)
    return first, start - timedelta(days=days), start, end


def period_figures(conn: Connection, account_ids: list[int], days: int) -> dict | None:
    """Views and net subscribers of the last `days` days Google knows about, and the views
    `days` days usually bring (see `verdict.usual`). None unless every one of these accounts
    has figures from Google.

    The period ends on the last available day (`through`), one to two days ago. `usual` is
    None while the history before the period is too short.
    """
    found = window(conn, account_ids, days)
    if found is None:
        return None
    first, _, start, end = found
    marks = ", ".join(["%s"] * len(account_ids))
    since = start - timedelta(days=verdict.USUAL_WEEKS * 7)
    rows = conn.execute(
        "SELECT day, SUM(views) AS views, SUM(subscribers_gained) AS gained, "
        "SUM(subscribers_lost) AS lost FROM channel_analytics_days "
        f"WHERE account_id IN ({marks}) AND day BETWEEN %s AND %s GROUP BY day ORDER BY day",
        [*account_ids, since.isoformat(), end.isoformat()],
    ).fetchall()
    current = [row for row in rows if row["day"] >= start.isoformat()]

    def total(found: list, column: str) -> int | None:
        """A day without a row had no activity; rows without the figure say nothing."""
        known = [row[column] for row in found if row[column] is not None]
        return None if found and not known else sum(known)

    gained, lost = total(current, "gained"), total(current, "lost")
    by_day = {row["day"]: row["views"] for row in current}
    curve_start = max(start, first)
    curve = [
        (curve_start + timedelta(days=step)).isoformat()
        for step in range((end - curve_start).days + 1)
    ]
    return {
        "through": end.isoformat(),
        "start": start.isoformat(),
        "views": total(current, "views"),
        "usual": verdict.usual({row["day"]: row["views"] for row in rows}, first, start, days),
        "comparable_from": ready if (ready := verdict.comparable_from(first, days)) > end else None,
        "net_subscribers": None if gained is None or lost is None else gained - lost,
        "daily_views": [[day, by_day.get(day, 0)] for day in curve],
    }


# --- Fetching ----------------------------------------------------------------------------


def fetch_days(token: str, start_date: str, end_date: str) -> list[dict]:
    """One row per day and format, with the columns of `channel_analytics_days`."""
    rows = _report(
        token,
        {
            "startDate": start_date,
            "endDate": end_date,
            "dimensions": "day,creatorContentType",
            "metrics": ",".join(METRICS),
            "sort": "day",
        },
    )
    found = []
    for row in rows:
        try:
            day, code, *values = row
            entry = {"day": str(day), "format": _format(code)}
            for column, value in zip(METRICS.values(), values, strict=True):
                kind = float if column in FLOATS else int
                entry[column] = None if value is None else kind(value)
        except (TypeError, ValueError):
            continue  # one odd row must not hide the others
        if not entry["views"]:
            entry["avg_view_percentage"] = None  # nothing watched: Google's 0 is not a figure
        found.append(entry)
    return found


def fetch_formats(token: str, video_ids: list[str], start: str, end: str) -> dict[str, str]:
    """The format of each video, by video ID. A video without views in the period, or of a
    format ViewFlare does not know, is left out."""
    found: dict[str, str] = {}
    for first in range(0, len(video_ids), VIDEO_BATCH):
        rows = _report(
            token,
            {
                "startDate": start,
                "endDate": end,
                "dimensions": "video,creatorContentType",
                "filters": "video==" + ",".join(video_ids[first : first + VIDEO_BATCH]),
                "metrics": "views",
                "sort": "-views",  # if a video had two formats, the most viewed one wins
                "maxResults": VIDEO_BATCH,
            },
        )
        for row in rows:
            try:
                video, code, _ = row
            except (TypeError, ValueError):
                continue
            if _format(code) in VIDEO_FORMATS.values():
                found.setdefault(str(video), _format(code))
    return found


def _store_days(conn: Connection, account_id: int, rows: list[dict]) -> None:
    """Replace the days Google answered about. A day missing from the answer keeps its rows:
    Google sometimes answers nothing for a while, and that must not erase them."""
    columns = ["day", "format", *METRICS.values()]
    with transaction(conn):
        lock(conn, f"analytics_days:{account_id}")
        conn.executemany(
            "DELETE FROM channel_analytics_days WHERE account_id = %s AND day = %s",
            [(account_id, day) for day in {row["day"] for row in rows}],
        )
        conn.executemany(
            f"INSERT INTO channel_analytics_days (account_id, {', '.join(columns)}) "
            f"VALUES (%s, {', '.join(['%s'] * len(columns))}) "
            "ON CONFLICT (account_id, day, format) DO UPDATE SET "
            + ", ".join(f"{column} = excluded.{column}" for column in METRICS.values()),
            [(account_id, *(row[column] for column in columns)) for row in rows],
        )


def _sync_formats(conn: Connection, token: str, account_id: int, end: str) -> None:
    """Ask the format of the videos YouTube has not told it for yet."""
    videos = conn.execute(
        "SELECT platform_id, published_at FROM videos "
        "WHERE account_id = %s AND removed_at IS NULL AND format IS NULL",
        (account_id,),
    ).fetchall()
    if not videos:
        return
    # A day early: Google counts days in Pacific time, behind UTC.
    oldest = date.fromisoformat(min(v["published_at"] for v in videos)[:10]) - timedelta(days=1)
    start = max(oldest.isoformat(), FIRST_FORMAT_DAY)
    if start > end:
        return  # released today: Google has nothing yet
    formats = fetch_formats(token, [v["platform_id"] for v in videos], start, end)
    with transaction(conn):
        if not studio.still_connected(conn, account_id):
            return
        conn.executemany(
            "UPDATE videos SET format = %s WHERE account_id = %s AND platform_id = %s",
            [(found, account_id, video) for video, found in formats.items()],
        )


def sync_account(conn: Connection, settings: Settings, account_id: int) -> None:
    """Fetch the days and video formats of one connected account. Raises google.GoogleError."""
    vault = studio._require_configured(settings)
    row = conn.execute(
        "SELECT g.*, s.synced_at AS analytics_synced_at, EXISTS ("
        "SELECT 1 FROM channel_analytics_days d WHERE d.account_id = g.account_id"
        ") AS has_days FROM google_connections g "
        "LEFT JOIN channel_analytics_syncs s ON s.account_id = g.account_id "
        "WHERE g.account_id = %s",
        (account_id,),
    ).fetchone()
    if row is None:
        return
    # Google's newest data is a day or two old: ask up to yesterday, never the future.
    yesterday = _now().date() - timedelta(days=1)
    start = yesterday - timedelta(days=BACKFILL_DAYS - 1)
    # Nothing stored yet: an empty first answer must not cost the channel its backfill.
    if row["analytics_synced_at"] and row["has_days"]:
        last = date.fromisoformat(row["analytics_synced_at"][:10])
        start = max(start, min(last, yesterday) - timedelta(days=REFRESH_DAYS))
    token = studio._access_token(conn, settings, vault, row)
    _store_days(conn, account_id, fetch_days(token, start.isoformat(), yesterday.isoformat()))
    _sync_formats(conn, token, account_id, yesterday.isoformat())


def _record(conn: Connection, account_id: int, error: str | None) -> None:
    """Keep how the last sync went; `synced_at` moves only when a sync worked."""
    with transaction(conn):
        conn.execute(
            "INSERT INTO channel_analytics_syncs (account_id, synced_at, error) VALUES (%s, "
            "%s, %s) "
            "ON CONFLICT (account_id) DO UPDATE SET error = excluded.error, "
            "synced_at = coalesce(excluded.synced_at, channel_analytics_syncs.synced_at)",
            (account_id, None if error else _iso(_now()), error),
        )


def sync_all(conn: Connection, settings: Settings, *, force: bool = False) -> list[str]:
    """Sync every connected, active account whose channel keeps "Studio metrics" on.

    Returns the error messages of the accounts that failed; the others go on. Without
    `force`, an account synced less than SYNC_EVERY ago is left alone.
    """
    if not switch.network_on(conn, "youtube"):
        return []
    if not settings.google_configured:
        return []
    off = features.disabled_channels(conn, FEATURE)
    errors: list[str] = []
    due_before = _iso(_now() - studio.SYNC_EVERY)
    for row in conn.execute(
        "SELECT accounts.id, accounts.channel_id, g.needs_reconnect, s.synced_at "
        "FROM google_connections g JOIN accounts ON accounts.id = g.account_id "
        "JOIN channels ON channels.id = accounts.channel_id "
        "LEFT JOIN channel_analytics_syncs s ON s.account_id = g.account_id "
        "WHERE accounts.user_id = viewflare_user_id() AND accounts.archived_at IS NULL "
        "AND channels.archived_at IS NULL "
        "ORDER BY accounts.id"
    ).fetchall():
        if row["channel_id"] in off or row["needs_reconnect"]:
            continue
        if not force and row["synced_at"] and row["synced_at"] > due_before:
            continue
        try:
            sync_account(conn, settings, row["id"])
        except (google.GoogleError, VaultError, studio.StudioError) as exc:
            message = str(exc)
            if isinstance(exc, google.GoogleError) and exc.needs_reconnect:
                with transaction(conn):
                    conn.execute(
                        "UPDATE google_connections SET needs_reconnect = true WHERE "
                        "account_id = %s",
                        (row["id"],),
                    )
                message = "Google no longer accepts this connection. Connect again."
        except Exception as exc:  # one account must never stop the others
            log.exception("Channel analytics sync failed")
            message = f"Unexpected error ({type(exc).__name__}). See the ViewFlare logs."
        else:
            _record(conn, row["id"], None)
            continue
        _record(conn, row["id"], message)
        errors.append(message)
    return errors
