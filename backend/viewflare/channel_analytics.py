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
import sqlite3
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlencode

from viewflare import features, google, studio
from viewflare.config import Settings
from viewflare.vault import VaultError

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


def _store_days(conn: sqlite3.Connection, account_id: int, rows: list[dict]) -> None:
    """Replace the days Google answered about. A day missing from the answer keeps its rows:
    Google sometimes answers nothing for a while, and that must not erase them."""
    columns = ["day", "format", *METRICS.values()]
    with conn:
        conn.executemany(
            "DELETE FROM channel_analytics_days WHERE account_id = ? AND day = ?",
            [(account_id, day) for day in {row["day"] for row in rows}],
        )
        conn.executemany(
            f"INSERT OR REPLACE INTO channel_analytics_days (account_id, {', '.join(columns)}) "
            f"VALUES (?, {', '.join('?' * len(columns))})",
            [(account_id, *(row[column] for column in columns)) for row in rows],
        )


def _sync_formats(conn: sqlite3.Connection, token: str, account_id: int, end: str) -> None:
    """Ask the format of the videos YouTube has not told it for yet."""
    videos = conn.execute(
        "SELECT platform_id, published_at FROM videos "
        "WHERE account_id = ? AND removed_at IS NULL AND format IS NULL",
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
    with conn:
        conn.executemany(
            "UPDATE videos SET format = ? WHERE account_id = ? AND platform_id = ?",
            [(found, account_id, video) for video, found in formats.items()],
        )


def sync_account(conn: sqlite3.Connection, settings: Settings, account_id: int) -> None:
    """Fetch the days and video formats of one connected account. Raises google.GoogleError."""
    vault = studio._require_configured(settings)
    row = conn.execute(
        "SELECT g.*, s.synced_at AS analytics_synced_at, EXISTS ("
        "SELECT 1 FROM channel_analytics_days d WHERE d.account_id = g.account_id"
        ") AS has_days FROM google_connections g "
        "LEFT JOIN channel_analytics_syncs s ON s.account_id = g.account_id "
        "WHERE g.account_id = ?",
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


def _record(conn: sqlite3.Connection, account_id: int, error: str | None) -> None:
    """Keep how the last sync went; `synced_at` moves only when a sync worked."""
    with conn:
        conn.execute(
            "INSERT INTO channel_analytics_syncs (account_id, synced_at, error) VALUES (?, ?, ?) "
            "ON CONFLICT (account_id) DO UPDATE SET error = excluded.error, "
            "synced_at = coalesce(excluded.synced_at, synced_at)",
            (account_id, None if error else _iso(_now()), error),
        )


def sync_all(conn: sqlite3.Connection, settings: Settings, *, force: bool = False) -> list[str]:
    """Sync every connected, active account whose channel keeps "Studio metrics" on.

    Returns the error messages of the accounts that failed; the others go on. Without
    `force`, an account synced less than SYNC_EVERY ago is left alone.
    """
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
        "WHERE accounts.archived_at IS NULL AND channels.archived_at IS NULL"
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
                with conn:
                    conn.execute(
                        "UPDATE google_connections SET needs_reconnect = 1 WHERE account_id = ?",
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
