"""Traffic sources: where views come from (search, suggested videos, Shorts feed...), for
each video and for the whole channel, from the YouTube Analytics API.

Read-only, through the Google connection made for Studio metrics. The figures cover a
video's whole life (or the channel's, since its oldest tracked video) and arrive with
Google's delay of one to two days. Each connection is synced at most every
`studio.SYNC_EVERY`; a recent video is fetched again at each sync, an older one weekly,
and one sync fetches at most `MAX_VIDEOS_PER_SYNC` videos so a big channel can't stall
the hourly refresh (the rest follow at the next syncs).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from viewflare.analytics import studio
from viewflare.content import history
from viewflare.core import features, switch
from viewflare.core.config import Settings
from viewflare.core.db import Connection, Row, lock, transaction
from viewflare.core.vault import VaultError
from viewflare.platforms import google

FEATURE = "traffic_sources"
CHANNEL = ""  # the `video_platform_id` of the whole channel's rows
RECENT = timedelta(days=30)  # videos younger than this are fetched at every sync
OLD_EVERY = timedelta(days=7)  # older videos barely move: once a week is enough
MAX_VIDEOS_PER_SYNC = 100

# Plain labels, in the order the page lists them when views are equal.
LABELS = {
    "search": "Search",
    "suggested": "Suggested videos",
    "shorts": "Shorts feed",
    "browse": "Browse",
    "external": "External",
    "channel": "Channel page",
    "playlists": "Playlists",
    "other": "Other",
}

# Google's insightTrafficSourceType codes; any code not listed here counts as "other".
GROUPS = {
    "YT_SEARCH": "search",
    "RELATED_VIDEO": "suggested",
    "SHORTS": "shorts",
    "SUBSCRIBER": "browse",  # "Browse features" in Studio: home page, subscriptions feed
    "EXT_URL": "external",
    "NO_LINK_EMBEDDED": "external",
    "YT_CHANNEL": "channel",
    "PLAYLIST": "playlists",
    "YT_PLAYLIST_PAGE": "playlists",
}

# The Reporting API's numeric `traffic_source_type` codes (reach report by source), under the
# same names as above. Documented codes without a source of their own count as "other"; a
# code Google adds later stays visible as "unknown:<code>".
REACH_GROUPS = {
    "3": "browse",  # Browse features
    "4": "channel",
    "5": "search",
    "7": "suggested",
    "9": "external",
    "14": "playlists",
    "18": "playlists",  # playlist pages
    "24": "shorts",
}
REACH_OTHER = frozenset(
    str(code) for code in (0, 1, 8, 11, 17, 19, 20, 23, 25, 26, 27, 28, 29, 30, 31, 32, 34)
)

log = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def group(rows: list[tuple[str, int]]) -> list[dict]:
    """Google's (code, views) rows as plain sources, most views first, empty ones left out."""
    totals = dict.fromkeys(LABELS, 0)
    for code, views in rows:
        totals[GROUPS.get(code, "other")] += views
    order = list(LABELS)
    return [
        {"source": key, "label": LABELS[key], "views": views}
        for key, views in sorted(totals.items(), key=lambda kv: (-kv[1], order.index(kv[0])))
        if views > 0
    ]


# --- Fetching ----------------------------------------------------------------------------


def fetch(token: str, start_date: str, end_date: str, video: str | None) -> list[tuple[str, int]]:
    """Views by traffic source code, for one video or (video=None) the whole channel."""
    params = {
        "ids": "channel==MINE",
        "startDate": start_date,
        "endDate": end_date,
        "metrics": "views",
        "dimensions": "insightTrafficSourceType",
        "sort": "-views",
    }
    if video is not None:
        params["filters"] = f"video=={video}"
    data = google._json("GET", f"{google.ANALYTICS_URL}?{urlencode(params)}", token=token)
    found = []
    for row in data.get("rows") or []:
        try:
            code, views = row
            found.append((str(code), int(views)))
        except (TypeError, ValueError):
            continue  # one odd row must not hide the others
    return found


def _store(conn: Connection, account_id: int, video: str, rows: list) -> None:
    """Replace the split of a video (or the channel). An empty answer keeps the stored
    split: Google sometimes answers nothing for a while, and that must not erase it."""
    with transaction(conn):
        lock(conn, f"traffic:{account_id}")  # a manual and a scheduled sync may overlap
        if rows:
            conn.execute(
                "DELETE FROM traffic_views WHERE account_id = %s AND video_platform_id = %s",
                (account_id, video),
            )
            conn.executemany(
                "INSERT INTO traffic_views (account_id, video_platform_id, source, views) "
                "VALUES (%s, %s, %s, %s) "
                "ON CONFLICT (account_id, video_platform_id, source) "
                "DO UPDATE SET views = traffic_views.views + excluded.views",
                [(account_id, video, code, views) for code, views in rows],
            )
        conn.execute(
            "INSERT INTO traffic_fetches (account_id, video_platform_id, fetched_at) "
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
        "LEFT JOIN traffic_fetches f ON f.account_id = videos.account_id "
        "AND f.video_platform_id = videos.platform_id "
        "WHERE videos.account_id = %s AND videos.removed_at IS NULL "
        "AND (videos.published_at AT TIME ZONE 'UTC')::date <= %s "
        "AND (f.fetched_at IS NULL "
        "OR (videos.published_at >= %s AND f.fetched_at < %s) OR f.fetched_at < %s) "
        "ORDER BY f.fetched_at IS NOT NULL, videos.published_at DESC LIMIT %s",
        (account_id, end, young_since, recent_before, old_before, MAX_VIDEOS_PER_SYNC),
    ).fetchall()


def sync_account(conn: Connection, settings: Settings, account_id: int) -> None:
    """Fetch the traffic sources of one connected account. Raises google.GoogleError."""
    vault = studio._require_configured(settings)
    row = conn.execute(
        "SELECT * FROM google_connections WHERE account_id = %s", (account_id,)
    ).fetchone()
    if row is None:
        return
    oldest = conn.execute(
        "SELECT min(published_at) FROM videos WHERE account_id = %s AND removed_at IS NULL",
        (account_id,),
    ).fetchone()[0]
    if oldest is None:
        return  # no video yet: nothing to split
    # Google's newest data is a day or two old: ask up to yesterday, never the future.
    end = (_now() - timedelta(days=1)).date().isoformat()
    token = studio._access_token(conn, settings, vault, row)
    if oldest[:10] <= end:
        _store(conn, account_id, CHANNEL, fetch(token, _start(oldest), end, None))
    for video in _due_videos(conn, account_id, end):
        try:
            rows = fetch(token, _start(video["published_at"]), end, video["platform_id"])
        except google.GoogleError as exc:
            if exc.needs_reconnect:
                raise
            # One video Google refuses (made private, moved) must not block the others:
            # it is tried again at its next turn, like a fetched one.
            log.warning("Traffic sources of one video failed: %s", exc)
            rows = []
        _store(conn, account_id, video["platform_id"], rows)


def _start(published_at: str) -> str:
    """The first day to ask for. Google counts days in Pacific time, behind UTC: start a day
    early so the views of the release day are never cut off."""
    return (datetime.fromisoformat(published_at[:10]) - timedelta(days=1)).date().isoformat()


def _record(conn: Connection, account_id: int, error: str | None) -> None:
    with transaction(conn):
        conn.execute(
            "INSERT INTO traffic_syncs (account_id, synced_at, error) VALUES (%s, %s, %s) "
            "ON CONFLICT (account_id) DO UPDATE SET error = excluded.error, "
            "synced_at = coalesce(excluded.synced_at, traffic_syncs.synced_at)",
            (account_id, None if error else _iso(_now()), error),
        )


def sync_all(conn: Connection, settings: Settings, *, force: bool = False) -> list[str]:
    """Sync every connected, active account whose channel keeps "Traffic sources" on.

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
        "SELECT accounts.id, accounts.channel_id, g.needs_reconnect, t.synced_at "
        "FROM google_connections g JOIN accounts ON accounts.id = g.account_id "
        "JOIN channels ON channels.id = accounts.channel_id "
        "LEFT JOIN traffic_syncs t ON t.account_id = g.account_id "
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
            log.exception("Traffic sources sync failed")
            message = f"Unexpected error ({type(exc).__name__}). See the ViewFlare logs."
        else:
            _record(conn, row["id"], None)
            continue
        _record(conn, row["id"], message)
        errors.append(message)
    return errors


# --- Reading -----------------------------------------------------------------------------


def list_by_channel(conn: Connection) -> list[dict]:
    """Every active channel with a YouTube account, with its split and each video's.

    `videos` maps a video's ViewFlare ID to its sources. Reads the database only.
    """
    channels: dict[int, dict] = {}
    rows = conn.execute(
        "SELECT channels.id AS channel_id, channels.name, accounts.id AS account_id, "
        "g.account_id IS NOT NULL AS connected, coalesce(g.needs_reconnect, false) AS reconnect, "
        "t.synced_at, t.error FROM accounts "
        "JOIN channels ON channels.id = accounts.channel_id "
        "LEFT JOIN google_connections g ON g.account_id = accounts.id "
        "LEFT JOIN traffic_syncs t ON t.account_id = accounts.id "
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
            "total": [],
            "videos": {},
            "_account": row["account_id"],
        }
    for channel in channels.values():
        account_id = channel.pop("_account")
        by_video: dict[str, list[tuple[str, int]]] = {}
        for row in conn.execute(
            "SELECT coalesce(videos.id::text, '') AS video_id, t.source, t.views "
            "FROM traffic_views t LEFT JOIN videos ON videos.account_id = t.account_id "
            "AND videos.platform_id = t.video_platform_id AND videos.removed_at IS NULL "
            "WHERE t.account_id = %s AND (t.video_platform_id = '' OR videos.id IS NOT NULL) "
            "ORDER BY t.video_platform_id, t.source",
            (account_id,),
        ):
            by_video.setdefault(str(row["video_id"]), []).append((row["source"], row["views"]))
        channel["total"] = group(by_video.pop("", []))
        channel["videos"] = {video: group(rows) for video, rows in by_video.items()}
    return list(channels.values())


def reach_source(code: str) -> str:
    """The source a reach report code belongs to."""
    return REACH_GROUPS.get(code) or ("other" if code in REACH_OTHER else f"unknown:{code}")


def _rate(impressions: int, clicks: float) -> dict:
    return {
        "impressions": impressions,
        "clicks": clicks,
        "ctr": clicks / impressions if impressions else None,
    }


def reach_by_source(
    conn: Connection,
    *,
    channel_id: int | None = None,
    video_id: int | None = None,
    start: str | None = None,
    end: str | None = None,
) -> dict[str, dict]:
    """Thumbnail impressions, clicks and rate by traffic source, for a channel or a video.

    `start` and `end` are inclusive days (YYYY-MM-DD). Long videos, Shorts and videos whose
    format is unknown are returned apart and must never be added up or compared: views from
    the Shorts feed are not impressions, so a Short's rate means something else. `ctr` is a
    ratio (0.05 = 5%), None without impressions. Reads the database only.
    """
    if (channel_id is None) == (video_id is None):
        raise ValueError("Give a channel or a video.")
    where = ["videos.id = %s" if video_id is not None else "accounts.channel_id = %s"]
    where.append("accounts.platform = 'youtube'")
    where.append("accounts.user_id = viewflare_user_id()")
    values: list = [video_id if video_id is not None else channel_id]
    for day, operator in ((start, ">="), (end, "<=")):
        if day:
            where.append(f"r.day {operator} %s")
            values.append(day.replace("-", ""))  # stored as the report writes it
    groups: dict[str, dict[str, list]] = {"long": {}, "shorts": {}, "unknown": {}}
    for row in conn.execute(
        "SELECT videos.format, videos.duration_seconds, r.source, "
        "sum(r.impressions) AS impressions, sum(r.clicks) AS clicks "
        "FROM video_reach_source_days r JOIN accounts ON accounts.id = r.account_id "
        "LEFT JOIN videos ON videos.account_id = r.account_id "
        "AND videos.platform_id = r.video_platform_id "
        "WHERE accounts.user_id = viewflare_user_id() AND accounts.archived_at IS NULL "
        f"AND {' AND '.join(where)} "
        "GROUP BY videos.format, videos.duration_seconds, r.source "
        "ORDER BY videos.format NULLS FIRST, videos.duration_seconds NULLS FIRST, r.source",
        values,
    ):
        short = history.is_short(row["format"], row["duration_seconds"])
        kind = "unknown" if short is None else "shorts" if short else "long"
        total = groups[kind].setdefault(reach_source(row["source"]), [0, 0.0])
        total[0] += row["impressions"]
        total[1] += row["clicks"]
    order = list(LABELS)
    return {
        kind: _rate(sum(n for n, _ in sources.values()), sum(c for _, c in sources.values()))
        | {
            "sources": [
                {
                    "source": key,
                    "label": LABELS.get(key) or f"Unknown ({key.partition(':')[2]})",
                    **_rate(*figures),
                }
                for key, figures in sorted(
                    sources.items(),
                    key=lambda kv: (
                        -kv[1][0],
                        order.index(kv[0]) if kv[0] in order else len(order),
                        kv[0],
                    ),
                )
            ]
        }
        for kind, sources in groups.items()
    }
