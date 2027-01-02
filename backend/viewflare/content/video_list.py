"""The Videos table: what it can be filtered and sorted by, and one page of it."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

from viewflare.analytics import networks, studio, video_verdict
from viewflare.content import history, videos
from viewflare.core import limits, switch
from viewflare.core.db import Connection

VIDEOS_PER_PAGE = 50
# Figures about the last 24 hours, hidden once the last refresh is too old to speak of them.
# As `history.stale_after`: an older YouTube video is read once a day, so it may be older.
_FRESH = (
    "videos.synced_at >= now() - make_interval(secs => CASE WHEN videos.synced_at "
    f"- videos.published_at >= make_interval(secs => {history.DAILY_FROM}) AND EXISTS "
    "(SELECT 1 FROM accounts a WHERE a.user_id = viewflare_user_id() "
    "AND a.id = videos.account_id AND a.platform = 'youtube') "
    f"THEN {history.DAILY_STALE_AFTER} ELSE {history.STALE_AFTER} END)"
)
VIEWS_24H = f"CASE WHEN {_FRESH} THEN videos.views_24h END"
# Sort keys the Videos table offers, mapped to columns: never put user text in SQL.
VIDEO_SORTS = {
    "published": "videos.published_at",
    "views": "videos.views",
    "views_24h": VIEWS_24H,
    "likes": "videos.likes",
    "comments": "videos.comments",
    "ctr": "s.ctr",
    "watched": "s.avg_view_percentage",
    "subs": "s.subscribers_gained",
    "shares": "videos.shares",
    "saves": "videos.saves",
}
VIDEO_PERIODS = {"7d": 7, "28d": 28, "90d": 90}


class VideoQuery(BaseModel):
    """Filters, sort and page of the Videos table. Every field has a default."""

    channel_id: int | None = None
    # One video, for its page.
    video_id: int | None = None
    # One network; left out, every network, then listed by date only.
    network: Literal["youtube", "instagram", "tiktok"] | None = None
    q: str = ""
    period: Literal["all", "7d", "28d", "90d"] = "all"
    # The chip pressed above the table.
    show: Literal["all", "look", "rising", "short", "long"] = "all"
    sort: Literal[
        "published",
        "views",
        "views_24h",
        "likes",
        "comments",
        "shares",
        "saves",
        "ctr",
        "watched",
        "subs",
    ] = "published"
    order: Literal["desc", "asc"] = "desc"
    page: int = Field(1, ge=1)
    per_page: int = Field(VIDEOS_PER_PAGE, ge=1, le=100)


def _video_channels(conn: Connection) -> list[dict]:
    """Active channels with something to list, with each account's refresh status: a connected
    YouTube account, or an Instagram or TikTok account with posts."""
    channels: dict[int, dict] = {}
    connections = studio.connection_states(conn)
    off = switch.off_networks(conn)
    for row in conn.execute(
        "SELECT channels.id AS channel_id, channels.name, "
        f"{switch.avatar_sql(conn, 'channels.avatar_url')}, accounts.id, "
        "accounts.platform, accounts.handle, accounts.url, "
        # Instagram and TikTok keep the state of their refresh with their connection.
        "coalesce(accounts.videos_synced_at, (SELECT max(synced_at) FROM videos "
        "WHERE videos.account_id = accounts.id)) AS videos_synced_at, "
        "coalesce(accounts.videos_error, "
        "(SELECT error FROM instagram_connections i WHERE i.account_id = accounts.id), "
        "(SELECT error FROM tiktok_connections t WHERE t.account_id = accounts.id)) "
        "AS videos_error, "
        "(SELECT count(*) FROM videos WHERE videos.account_id = accounts.id "
        "AND videos.removed_at IS NULL) AS video_count "
        "FROM accounts JOIN channels ON channels.id = accounts.channel_id "
        "WHERE accounts.user_id = viewflare_user_id() AND accounts.platform_id IS NOT NULL "
        "AND accounts.archived_at IS NULL AND channels.archived_at IS NULL "
        "ORDER BY channels.created_at, channels.id, accounts.platform = 'youtube' DESC, "
        "accounts.id"
    ):
        account = dict(row)
        if account["platform"] in off or (
            account["platform"] != "youtube" and not account["video_count"]
        ):
            continue
        account["google"] = connections.get(account["id"], {"connected": False})
        channel_id = account.pop("channel_id")
        name, avatar_url = account.pop("name"), account.pop("avatar_url")
        channel = channels.setdefault(
            channel_id,
            {"id": channel_id, "name": name, "avatar_url": avatar_url, "accounts": []},
        )
        channel["accounts"].append(account)
    return list(channels.values())


def _video_url(platform: str, handle: str | None, platform_id: str) -> str | None:
    """The post on its network; None when its address is not known (Instagram)."""
    if platform == "youtube":
        return f"https://www.youtube.com/watch?v={platform_id}"
    if platform == "tiktok" and handle:
        return f"https://www.tiktok.com/{handle}/video/{platform_id}"
    return None


def list_videos(conn: Connection, query: VideoQuery, auto_refresh: dict) -> dict:
    """One page of videos across the active accounts, filtered and sorted.

    Hidden counts (NULL) always sort last, whatever the order. Figures of two networks are
    never ranked against each other: a list mixing them is sorted by date.
    """
    channels = _video_channels(conn)
    chosen = [
        account
        for channel in channels
        if query.channel_id in (None, channel["id"])
        for account in channel["accounts"]
        if query.network in (None, account["platform"])
    ]
    account_ids = [account["id"] for account in chosen]
    youtube_ids = [account["id"] for account in chosen if account["platform"] == "youtube"]
    listed_networks = {account["platform"] for account in chosen if account["video_count"]}
    where = [
        f"videos.account_id IN ({','.join(['%s'] * len(account_ids)) or 'NULL'})",
        "videos.removed_at IS NULL",
        "videos.user_id = viewflare_user_id()",
    ]
    params: list = list(account_ids)
    if query.video_id is not None:
        where.append("videos.id = %s")
        params.append(query.video_id)
    if query.q.strip():
        escaped = query.q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where.append("videos.title ILIKE %s ESCAPE '\\'")
        params.append(f"%{escaped}%")
    if query.period != "all":
        where.append("videos.published_at >= now() - make_interval(days => %s)")
        params.append(VIDEO_PERIODS[query.period])
    now = int(datetime.now(UTC).timestamp())
    verdicts = video_verdict.judge(conn, youtube_ids, now, _FRESH)
    others = [i for i in account_ids if i not in youtube_ids]
    verdicts |= networks.judge(conn, others, now)
    # What each chip keeps of the videos matching the channel, the period and the search,
    # so its count is what a click on it shows.
    matching = conn.execute(
        f"SELECT id, account_id, {history.IS_SHORT_SQL} AS short, "
        f"({_FRESH}) AND videos.rising AS rising, "
        f"{VIEWS_24H} IS NOT NULL AS has_day "
        f"FROM videos WHERE {' AND '.join(where)}",
        params,
    ).fetchall()
    # A video of a channel that is off has no verdict, so no chip that draws a conclusion.
    chips = {
        "look": [
            row["id"]
            for row in matching
            if row["id"] in verdicts and verdicts[row["id"]].needs_look
        ],
        "rising": [row["id"] for row in matching if row["id"] in verdicts and row["rising"]],
        # Shorts and long videos are YouTube's formats.
        "short": [r["id"] for r in matching if r["short"] == 1 and r["account_id"] in youtube_ids],
        "long": [r["id"] for r in matching if r["short"] == 0 and r["account_id"] in youtube_ids],
    }
    if query.show != "all":
        where.append(f"videos.id IN ({','.join(['%s'] * len(chips[query.show])) or 'NULL'})")
        params.extend(chips[query.show])
    condition = " AND ".join(where)

    total = len(matching if query.show == "all" else chips[query.show])
    column = VIDEO_SORTS["published" if len(listed_networks) > 1 else query.sort]
    direction = "DESC" if query.order == "desc" else "ASC"
    rows = conn.execute(
        "SELECT videos.id, videos.account_id, accounts.channel_id, channels.name AS channel_name, "
        "videos.platform_id, videos.title, videos.published_at, videos.thumbnail_url, "
        "videos.duration_seconds, videos.format, videos.views, videos.likes, videos.comments, "
        "accounts.platform, accounts.handle, videos.media_type, videos.reach, videos.shares, "
        "videos.saves, videos.avg_watch_seconds, "
        f"{VIEWS_24H} AS views_24h, ({_FRESH}) AND videos.rising AS rising, "
        "videos.score, videos.score_peers, s.ctr AS studio_ctr, "
        "s.impressions AS studio_impressions, s.avg_view_seconds AS studio_avg_view_seconds, "
        "s.subscribers_gained AS studio_subscribers_gained, "
        "s.avg_view_percentage AS studio_avg_view_percentage FROM videos "
        "LEFT JOIN video_studio_stats s ON s.video_id = videos.id "
        "JOIN accounts ON accounts.id = videos.account_id "
        "JOIN channels ON channels.id = accounts.channel_id "
        f"WHERE {condition} ORDER BY ({column}) IS NULL, ({column}) {direction}, "
        f"videos.published_at {direction}, videos.id {direction} LIMIT %s OFFSET %s",
        [*params, query.per_page, (query.page - 1) * query.per_page],
    ).fetchall()
    found = []
    for row in rows:
        video = dict(row)
        video["url"] = _video_url(video["platform"], video.pop("handle"), video["platform_id"])
        short = history.is_short(video.pop("format"), video["duration_seconds"])
        video["is_short"] = bool(short)
        verdict = verdicts.get(video["id"])
        video["rising"] = verdict is not None and bool(video["rising"])
        studio_figures = {
            key: video.pop(f"studio_{key}")
            for key in (
                "ctr",
                "impressions",
                "avg_view_seconds",
                "avg_view_percentage",
                "subscribers_gained",
            )
        }
        video["studio"] = (
            studio_figures if any(v is not None for v in studio_figures.values()) else None
        )
        video["verdict"] = None if verdict is None else dataclasses.asdict(verdict)
        found.append(video)

    return {
        # The server's quota is the owner's business.
        "quota": None
        if limits.of_user(conn) is not None
        else {"used": videos.quota_used(conn), "limit": videos.DAILY_QUOTA},
        "auto_refresh": auto_refresh,
        "channels": channels,
        # The networks of the posts listed, before the search, period and chips.
        "networks": sorted(listed_networks),
        "videos": found,
        "total": total,
        # Whether any video of this channel, period and search has a 24-hour figure.
        "has_24h": any(row["has_day"] for row in matching),
        "chips": {name: len(ids) for name, ids in chips.items()},
        "page": query.page,
        "per_page": query.per_page,
    }
