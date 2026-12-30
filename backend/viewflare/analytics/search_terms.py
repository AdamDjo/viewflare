"""Search terms: the YouTube searches that brought viewers, for each video and for the whole
channel, from the YouTube Analytics API.

Read-only, through the Google connection made for Studio metrics. A video's terms cover its
whole life; the channel's cover the last `CHANNEL_DAYS` days, so they say what people search
for now. Figures arrive with Google's delay of one to two days, and Google returns at most
the top `TOP` terms. Each connection is synced at most every `studio.SYNC_EVERY`; a recent
video is fetched again at each sync, an older one weekly, and one sync fetches at most
`MAX_VIDEOS_PER_SYNC` videos so a big channel can't stall the hourly refresh.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from viewflare.analytics import studio
from viewflare.core import features, switch
from viewflare.core.config import Settings
from viewflare.core.db import Connection, Row, lock, transaction
from viewflare.core.vault import VaultError
from viewflare.platforms import google

FEATURE = "search_terms"
CHANNEL = ""  # the `video_platform_id` of the whole channel's rows
CHANNEL_DAYS = 28
TOP = 25  # the most Google returns for this report
RECENT = timedelta(days=30)  # videos younger than this are fetched at every sync
OLD_EVERY = timedelta(days=7)  # older videos barely move: once a week is enough
MAX_VIDEOS_PER_SYNC = 100
VIDEO_ERRORS = {400, 404}  # Google refuses this one video only

log = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


# --- Fetching ----------------------------------------------------------------------------


def fetch(token: str, start_date: str, end_date: str, video: str | None) -> list[tuple[str, int]]:
    """The top YouTube search terms and their views, for one video or (None) the channel."""
    scope = "insightTrafficSourceType==YT_SEARCH"
    params = {
        "ids": "channel==MINE",
        "startDate": start_date,
        "endDate": end_date,
        "metrics": "views",
        "dimensions": "insightTrafficSourceDetail",
        "filters": scope if video is None else f"video=={video};{scope}",
        "sort": "-views",
        "maxResults": TOP,
    }
    data = google._json("GET", f"{google.ANALYTICS_URL}?{urlencode(params)}", token=token)
    found = []
    for row in data.get("rows") or []:
        try:
            term, views = row
            term, views = str(term).strip(), int(views)
        except (TypeError, ValueError):
            continue  # one odd row must not hide the others
        if term and views > 0:
            found.append((term, views))
    return found[:TOP]


def _store(conn: Connection, account_id: int, video: str, rows: list) -> None:
    """Replace the terms of a video (or the channel). An empty answer keeps a video's stored
    terms: Google sometimes answers nothing for a while, and that must not erase them. The
    channel's window moves, so an empty answer there means no search views lately."""
    with transaction(conn):
        lock(conn, f"search_terms:{account_id}")  # a manual and a scheduled sync may overlap
        if rows or video == CHANNEL:
            conn.execute(
                "DELETE FROM search_terms WHERE account_id = %s AND video_platform_id = %s",
                (account_id, video),
            )
            conn.executemany(
                "INSERT INTO search_terms (account_id, video_platform_id, term, views) "
                "VALUES (%s, %s, %s, %s) "
                "ON CONFLICT (account_id, video_platform_id, term) "
                "DO UPDATE SET views = search_terms.views + excluded.views",
                [(account_id, video, term, views) for term, views in rows],
            )
        conn.execute(
            "INSERT INTO search_term_fetches (account_id, video_platform_id, fetched_at) "
            "VALUES (%s, %s, %s) ON CONFLICT (account_id, video_platform_id) "
            "DO UPDATE SET fetched_at = excluded.fetched_at",
            (account_id, video, _iso(_now())),
        )


def _due_videos(conn: Connection, account_id: int, end: str) -> list[Row]:
    """Videos to fetch now: never fetched first, then the newest; at most a batch."""
    now = _now()
    recent_before, old_before = _iso(now - studio.SYNC_EVERY), _iso(now - OLD_EVERY)
    young_since = _iso(now - RECENT)
    return conn.execute(
        "SELECT videos.platform_id, videos.published_at FROM videos "
        "LEFT JOIN search_term_fetches f ON f.account_id = videos.account_id "
        "AND f.video_platform_id = videos.platform_id "
        "WHERE videos.account_id = %s AND videos.removed_at IS NULL "
        "AND (videos.published_at AT TIME ZONE 'UTC')::date <= %s "
        "AND (f.fetched_at IS NULL "
        "OR (videos.published_at >= %s AND f.fetched_at < %s) OR f.fetched_at < %s) "
        "ORDER BY f.fetched_at IS NOT NULL, videos.published_at DESC LIMIT %s",
        (account_id, end, young_since, recent_before, old_before, MAX_VIDEOS_PER_SYNC),
    ).fetchall()


def _start(published_at: str) -> str:
    """The first day to ask for. Google counts days in Pacific time, behind UTC: start a day
    early so the views of the release day are never cut off."""
    return (datetime.fromisoformat(published_at[:10]) - timedelta(days=1)).date().isoformat()


def sync_account(conn: Connection, settings: Settings, account_id: int) -> None:
    """Fetch the search terms of one connected account. Raises google.GoogleError."""
    vault = studio._require_configured(settings)
    row = conn.execute(
        "SELECT * FROM google_connections WHERE account_id = %s", (account_id,)
    ).fetchone()
    if row is None:
        return
    has_videos = conn.execute(
        "SELECT 1 FROM videos WHERE account_id = %s AND removed_at IS NULL LIMIT 1",
        (account_id,),
    ).fetchone()
    if has_videos is None:
        return  # no video yet: nobody found the channel through search
    # Google's newest data is a day or two old: ask up to yesterday, never the future.
    yesterday = (_now() - timedelta(days=1)).date()
    end = yesterday.isoformat()
    token = studio._access_token(conn, settings, vault, row)
    since = (yesterday - timedelta(days=CHANNEL_DAYS - 1)).isoformat()
    _store(conn, account_id, CHANNEL, fetch(token, since, end, None))
    for video in _due_videos(conn, account_id, end):
        try:
            rows = fetch(token, _start(video["published_at"]), end, video["platform_id"])
        except google.GoogleError as exc:
            if exc.status not in VIDEO_ERRORS:
                # Quota, rate limit, outage, lost connection: stop here, and let the account
                # show the error and try again at the next sync.
                raise
            # One video Google refuses (made private, deleted) must not block the others:
            # it is tried again at its next turn, like a fetched one.
            log.warning("Search terms of one video failed: %s", exc)
            rows = []
        _store(conn, account_id, video["platform_id"], rows)


def _record(conn: Connection, account_id: int, error: str | None, *, synced: bool = True) -> None:
    """Keep how the last sync went; `synced_at` moves only when a sync worked."""
    with transaction(conn):
        conn.execute(
            "INSERT INTO search_term_syncs (account_id, synced_at, error) VALUES (%s, %s, %s) "
            "ON CONFLICT (account_id) DO UPDATE SET error = excluded.error, "
            "synced_at = coalesce(excluded.synced_at, search_term_syncs.synced_at)",
            (account_id, _iso(_now()) if synced and not error else None, error),
        )


def sync_all(conn: Connection, settings: Settings, *, force: bool = False) -> list[str]:
    """Sync every connected, active account whose channel keeps "Search terms" on.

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
        "LEFT JOIN search_term_syncs s ON s.account_id = g.account_id "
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
            log.exception("Search terms sync failed")
            message = f"Unexpected error ({type(exc).__name__}). See the ViewFlare logs."
        else:
            _record(conn, row["id"], None)
            continue
        # A lost connection is shown by `needs_reconnect`; storing it as an error would
        # outlive the reconnection until the next sync.
        if message.startswith("Google no longer"):
            _record(conn, row["id"], None, synced=False)
        else:
            _record(conn, row["id"], message)
        errors.append(message)
    return errors


# --- Reading -----------------------------------------------------------------------------


def list_by_channel(conn: Connection) -> list[dict]:
    """Every active channel with a YouTube account, with its top terms and each video's.

    `videos` maps a video's ViewFlare ID to its terms, most views first. Reads the
    database only.
    """
    channels: dict[int, dict] = {}
    rows = conn.execute(
        "SELECT channels.id AS channel_id, channels.name, accounts.id AS account_id, "
        "g.account_id IS NOT NULL AS connected, coalesce(g.needs_reconnect, false) AS reconnect, "
        "s.synced_at, s.error FROM accounts "
        "JOIN channels ON channels.id = accounts.channel_id "
        "LEFT JOIN google_connections g ON g.account_id = accounts.id "
        "LEFT JOIN search_term_syncs s ON s.account_id = accounts.id "
        "WHERE accounts.user_id = viewflare_user_id() AND accounts.platform = 'youtube' "
        "AND accounts.platform_id IS NOT NULL "
        "AND accounts.archived_at IS NULL AND channels.archived_at IS NULL "
        "ORDER BY channels.created_at, channels.id, accounts.id"
    ).fetchall()
    states = features.enabled_for_many(conn, sorted({row["channel_id"] for row in rows}))
    for row in rows:
        if row["channel_id"] in channels:
            continue  # one YouTube account per channel is shown, as on the Studio side
        channels[row["channel_id"]] = {
            "id": row["channel_id"],
            "name": row["name"],
            "enabled": states[row["channel_id"]][FEATURE],
            "connected": bool(row["connected"]),
            "needs_reconnect": bool(row["reconnect"]),
            "synced_at": row["synced_at"],
            "error": row["error"],
            "days": CHANNEL_DAYS,
            "total": [],
            "videos": {},
            "_account": row["account_id"],
        }
    for channel in channels.values():
        account_id = channel.pop("_account")
        by_video: dict[str, list[dict]] = {}
        for row in conn.execute(
            "SELECT coalesce(videos.id::text, '') AS video_id, t.term, t.views "
            "FROM search_terms t LEFT JOIN videos ON videos.account_id = t.account_id "
            "AND videos.platform_id = t.video_platform_id AND videos.removed_at IS NULL "
            "WHERE t.account_id = %s AND (t.video_platform_id = '' OR videos.id IS NOT NULL) "
            "ORDER BY t.views DESC, t.term",
            (account_id,),
        ):
            by_video.setdefault(str(row["video_id"]), []).append(
                {"term": row["term"], "views": row["views"]}
            )
        channel["total"] = by_video.pop("", [])
        channel["videos"] = by_video
    return list(channels.values())
