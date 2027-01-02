"""Audience retention: for each video, the share of viewers still watching at each moment,
and where most of them leave, from the YouTube Analytics API.

Read-only, through the Google connection made for Studio metrics, and switched on or off
with the "Studio metrics" feature of the channel. A curve covers the video's whole life and
arrives with Google's delay of one to two days; Google has no curve for a video with too
few views. Each connection is synced at most every `studio.SYNC_EVERY`; a recent video is
fetched again at each sync, an older one weekly, and one sync fetches at most
`MAX_VIDEOS_PER_SYNC` videos so a big channel can't stall the hourly refresh.

The biggest drop is the largest fall between two neighbouring points of the curve. The
first and last `EDGE` of the video are left out: almost every video loses viewers in its
first seconds and at its end screen, and that says nothing about the content.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from statistics import median
from urllib.parse import urlencode

from viewflare.analytics import studio
from viewflare.core import features, switch
from viewflare.core.config import Settings
from viewflare.core.db import Connection, Row, transaction
from viewflare.core.vault import VaultError
from viewflare.platforms import google

FEATURE = "studio_metrics"
RECENT = timedelta(days=30)  # videos younger than this are fetched at every sync
OLD_EVERY = timedelta(days=7)  # older curves barely move: once a week is enough
MAX_VIDEOS_PER_SYNC = 100
VIDEO_ERRORS = {400, 404}  # Google refuses this one video only
EDGE = 0.03  # share of the video ignored at each end when looking for the biggest drop

log = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def biggest_drop(points: list[list[float]]) -> dict | None:
    """The largest fall between two neighbouring points, away from both ends.

    `points` are [elapsed ratio, audience watch ratio, ...] sorted by elapsed ratio. Returns
    where the fall ends (`at`, as a ratio of the video) and its size (`fall`, as a share of
    the starting audience), or None when the curve never falls.
    """
    best: dict | None = None
    for before, after in zip(points, points[1:], strict=False):
        if before[0] < EDGE or after[0] > 1 - EDGE:
            continue
        fall = before[1] - after[1]
        if fall > 0 and (best is None or fall > best["fall"]):
            best = {"at": after[0], "fall": round(fall, 4)}
    return best


# --- Fetching ----------------------------------------------------------------------------


def fetch(token: str, start_date: str, end_date: str, video: str) -> list[list[float]]:
    """The retention curve of one video, sorted; empty when Google has none yet."""
    params = {
        "ids": "channel==MINE",
        "startDate": start_date,
        "endDate": end_date,
        "metrics": "audienceWatchRatio,relativeRetentionPerformance",
        "dimensions": "elapsedVideoTimeRatio",
        "filters": f"video=={video}",
        "sort": "elapsedVideoTimeRatio",
    }
    data = google._json("GET", f"{google.ANALYTICS_URL}?{urlencode(params)}", token=token)
    points = []
    for row in data.get("rows") or []:
        try:
            ratio, watch, relative = row
            points.append(
                [float(ratio), float(watch), None if relative is None else float(relative)]
            )
        except (TypeError, ValueError):
            continue  # one odd row must not hide the others
    return sorted(points, key=lambda point: point[0])


def _store(conn: Connection, account_id: int, video: str, points: list) -> None:
    """Save a curve. An empty answer keeps the stored curve: Google sometimes answers
    nothing for a while, and that must not erase it."""
    with transaction(conn):
        conn.execute(
            "INSERT INTO retention_curves (account_id, video_platform_id, fetched_at, points) "
            "VALUES (%s, %s, %s, %s) ON CONFLICT (account_id, video_platform_id) DO UPDATE SET "
            "fetched_at = excluded.fetched_at, points = coalesce(excluded.points, "
            "retention_curves.points)",
            (account_id, video, _iso(_now()), json.dumps(points) if len(points) > 1 else None),
        )


def _due_videos(conn: Connection, account_id: int, end: str) -> list[Row]:
    """Videos to fetch now: never fetched first, then the newest; at most a batch."""
    now = _now()
    recent_before, old_before = _iso(now - studio.SYNC_EVERY), _iso(now - OLD_EVERY)
    young_since = _iso(now - RECENT)
    return conn.execute(
        "SELECT videos.platform_id, videos.published_at FROM videos "
        "LEFT JOIN retention_curves r ON r.account_id = videos.account_id "
        "AND r.video_platform_id = videos.platform_id "
        "WHERE videos.account_id = %s AND videos.removed_at IS NULL "
        "AND (videos.published_at AT TIME ZONE 'UTC')::date <= %s "
        "AND (r.fetched_at IS NULL "
        "OR (videos.published_at >= %s AND r.fetched_at < %s) OR r.fetched_at < %s) "
        "ORDER BY r.fetched_at IS NOT NULL, videos.published_at DESC LIMIT %s",
        (account_id, end, young_since, recent_before, old_before, MAX_VIDEOS_PER_SYNC),
    ).fetchall()


def _start(published_at: str) -> str:
    """The first day to ask for. Google counts days in Pacific time, behind UTC: start a day
    early so the release day is never cut off."""
    return (datetime.fromisoformat(published_at[:10]) - timedelta(days=1)).date().isoformat()


def sync_account(conn: Connection, settings: Settings, account_id: int) -> None:
    """Fetch the retention curves of one connected account. Raises google.GoogleError."""
    vault = studio._require_configured(settings)
    row = conn.execute(
        "SELECT * FROM google_connections WHERE account_id = %s", (account_id,)
    ).fetchone()
    if row is None:
        return
    # Google's newest data is a day or two old: ask up to yesterday, never the future.
    end = (_now() - timedelta(days=1)).date().isoformat()
    due = _due_videos(conn, account_id, end)
    if not due:
        return
    token = studio._access_token(conn, settings, vault, row)
    for video in due:
        try:
            points = fetch(token, _start(video["published_at"]), end, video["platform_id"])
        except google.GoogleError as exc:
            if exc.status not in VIDEO_ERRORS:
                # Quota, rate limit, outage, lost connection: stop here, store nothing, and
                # let the account show the error and try again at the next sync.
                raise
            # One video Google refuses (made private, deleted) must not block the others:
            # it is tried again at its next turn, like a fetched one.
            log.warning("Retention curve of one video failed: %s", exc)
            points = []
        _store(conn, account_id, video["platform_id"], points)


def _record(conn: Connection, account_id: int, error: str | None) -> None:
    with transaction(conn):
        conn.execute(
            "INSERT INTO retention_syncs (account_id, synced_at, error) VALUES (%s, %s, %s) "
            "ON CONFLICT (account_id) DO UPDATE SET error = excluded.error, "
            "synced_at = coalesce(excluded.synced_at, retention_syncs.synced_at)",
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
        "SELECT accounts.id, accounts.channel_id, g.needs_reconnect, r.synced_at "
        "FROM google_connections g JOIN accounts ON accounts.id = g.account_id "
        "JOIN channels ON channels.id = accounts.channel_id "
        "LEFT JOIN retention_syncs r ON r.account_id = g.account_id "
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
            log.exception("Retention sync failed")
            message = f"Unexpected error ({type(exc).__name__}). See the ViewFlare logs."
        else:
            _record(conn, row["id"], None)
            continue
        _record(conn, row["id"], message)
        errors.append(message)
    return errors


# --- Reading -----------------------------------------------------------------------------


def _curve(points_json: str | None, duration: int | None) -> dict | None:
    if not points_json:
        return None
    points = json.loads(points_json)
    relative = [point[2] for point in points if point[2] is not None]
    return {
        "points": [[point[0], point[1]] for point in points],
        "biggest_drop": biggest_drop(points),
        # Google's 0..1 rank against videos of a similar length; 0.5 is typical.
        "relative": round(median(relative), 3) if relative else None,
        "duration_seconds": duration,
    }


def list_curves(conn: Connection, video_ids: list[int]) -> list[dict]:
    """The channels of the given videos, with their state and each video's curve.

    `videos` maps a video's ViewFlare ID to its curve, or to None when Google has none yet;
    a video not fetched yet is missing. Reads the database only.
    """
    marks = ",".join(["%s"] * len(video_ids)) or "NULL"
    rows = conn.execute(
        "SELECT videos.id AS video_id, videos.duration_seconds, channels.id AS channel_id, "
        "channels.name, g.account_id IS NOT NULL AS connected, "
        "coalesce(g.needs_reconnect, false) AS reconnect, s.synced_at, s.error, "
        "r.fetched_at, r.points FROM videos "
        "JOIN accounts ON accounts.id = videos.account_id "
        "JOIN channels ON channels.id = accounts.channel_id "
        "LEFT JOIN google_connections g ON g.account_id = accounts.id "
        "LEFT JOIN retention_syncs s ON s.account_id = accounts.id "
        "LEFT JOIN retention_curves r ON r.account_id = videos.account_id "
        "AND r.video_platform_id = videos.platform_id "
        f"WHERE videos.user_id = viewflare_user_id() AND videos.id IN ({marks}) "
        "AND videos.removed_at IS NULL "
        "AND accounts.platform = 'youtube' "
        "ORDER BY channels.created_at, channels.id, videos.id",
        video_ids,
    ).fetchall()
    states = features.enabled_for_many(conn, sorted({row["channel_id"] for row in rows}))
    channels: dict[int, dict] = {}
    for row in rows:
        channel = channels.setdefault(
            row["channel_id"],
            {
                "id": row["channel_id"],
                "name": row["name"],
                "enabled": states[row["channel_id"]][FEATURE],
                "connected": bool(row["connected"]),
                "needs_reconnect": bool(row["reconnect"]),
                "synced_at": row["synced_at"],
                "error": row["error"],
                "videos": {},
            },
        )
        if row["fetched_at"] is not None:
            channel["videos"][str(row["video_id"])] = _curve(row["points"], row["duration_seconds"])
    return list(channels.values())
