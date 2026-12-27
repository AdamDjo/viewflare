"""The web app: a JSON API under /api, and the built web interface at /."""

from __future__ import annotations

import contextlib
import dataclasses
import re
import sqlite3
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlparse

from fastapi import APIRouter, BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import AwareDatetime, BaseModel, Field, field_validator

from viewflare import (
    __version__,
    changes,
    channel_analytics,
    comments,
    connections,
    discord,
    emails,
    features,
    growth,
    history,
    insights,
    instagram,
    money,
    networks,
    overview,
    releases,
    retention,
    schedule,
    scheduler,
    search_terms,
    studio,
    switch,
    traffic,
    video_verdict,
    videos,
    youtube,
)
from viewflare.config import LOOPBACK_HOSTS, Settings, load_settings
from viewflare.db import connect, init_db
from viewflare.links import LinkError, parse_instagram, parse_tiktok, parse_youtube
from viewflare.tiktok_routes import tiktok_router
from viewflare.vault import VaultError, load_or_create_key

KEY_TEST_COOLDOWN_SECONDS = 3
PLATFORM_LABELS = {"youtube": "YouTube", "tiktok": "TikTok", "instagram": "Instagram"}


def _is_loopback_host_header(host: str) -> bool:
    """Whether a Host header names this computer, with or without a port."""
    return re.sub(r":\d+$", "", host).strip("[]") in LOOPBACK_HOSTS


def _is_email(text: str) -> bool:
    """A light check: one @, a dotted domain, no spaces. No regex, so no slow backtracking."""
    if len(text) > 254 or any(char.isspace() for char in text) or text.count("@") != 1:
        return False
    local, domain = text.split("@")
    return bool(local) and "." in domain.strip(".") and not domain.startswith(".")


def _first_email(text: str | None) -> str | None:
    """The first email address written in a text (a channel description), if any."""
    for word in (text or "").split():
        word = word.strip("<>()[]{}\"',;:!?.")
        if "@" in word and _is_email(word):
            return word
    return None


class NewChannel(BaseModel):
    """What the "Add a channel" form sends. Empty strings count as not given."""

    name: str | None = None
    email_alias: str | None = None
    youtube_url: str | None = None
    tiktok_url: str | None = None
    instagram_url: str | None = None

    @field_validator("*", mode="before")
    @classmethod
    def blank_is_none(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class ChannelUpdate(BaseModel):
    """Rename a channel, set its email address (empty removes it), or archive and restore it.

    Omitted fields stay.
    """

    name: str | None = None
    email_alias: str | None = None
    archived: bool | None = None


class FeatureUpdate(BaseModel):
    """Switch features on (True) or off (False) for a channel. Omitted features stay."""

    features: dict[str, bool]


class SwitchUpdate(BaseModel):
    """Turn a channel on (True) or off (False)."""

    on: bool


class NetworkUpdate(BaseModel):
    """Turn a network on (True) or off (False) for the whole app."""

    on: bool


class RpmRange(BaseModel):
    low: str = Field("", max_length=20)
    high: str = Field("", max_length=20)


class RpmUpdate(BaseModel):
    currency: str = Field(money.CURRENCY, max_length=3)
    video: RpmRange = RpmRange()
    short: RpmRange = RpmRange()


class GoogleClient(BaseModel):
    """The OAuth client pasted in the Google form."""

    client_id: str = Field(max_length=connections.MAX_VALUE_CHARS)
    client_secret: str = Field(max_length=connections.MAX_VALUE_CHARS, repr=False)


class MailboxLogin(BaseModel):
    """What the mailbox form sends. A blank password keeps the one already saved."""

    user: str = Field(max_length=254)
    password: str = Field(default="", max_length=512, repr=False)
    host: str = Field(default="", max_length=253)
    port: int = connections.DEFAULT_IMAP_PORT


class YouTubeKey(BaseModel):
    """The YouTube Data API key pasted in the assistant."""

    api_key: str = Field(max_length=connections.MAX_VALUE_CHARS, repr=False)


class DiscordSetup(BaseModel):
    """What the Discord form sends. A blank webhook URL keeps the one already saved."""

    webhook_url: str = Field(default="", max_length=connections.MAX_VALUE_CHARS, repr=False)
    time: str = Field(default=discord.DEFAULT_TIME, max_length=5)


class DiscordTest(BaseModel):
    """Send a test to this webhook URL, or to the saved one when blank."""

    webhook_url: str = Field(default="", max_length=connections.MAX_VALUE_CHARS, repr=False)


class InstagramToken(BaseModel):
    # Checked by `instagram.connect`, so a refusal never repeats it.
    token: str
    # The account picked when the token covers several.
    user_id: str | None = Field(None, max_length=64)


class YouTubeLink(BaseModel):
    youtube_url: str = Field(max_length=2048)


class AccountUpdate(BaseModel):
    """Move an account to another channel, or archive and restore it. Omitted fields stay."""

    channel_id: int | None = None
    archived: bool | None = None


def _bad_request(field: str | None, message: str, status: int = 422) -> HTTPException:
    """An error the form can show next to the field it concerns."""
    return HTTPException(status_code=status, detail={"field": field, "message": message})


def _list_channels(
    conn: sqlite3.Connection, channel_id: int | None = None, *, include_archived: bool = False
) -> list[dict]:
    """Channels with their accounts, oldest first; or the one channel asked for.

    Archived channels and accounts are left out unless `include_archived` is set.
    """
    if channel_id is not None:
        where, params = "id = ?", (channel_id,)
    else:
        where, params = ("1" if include_archived else "archived_at IS NULL"), ()
    channels = [
        dict(row) | {"accounts": []}
        for row in conn.execute(
            f"SELECT id, name, email_alias, description, {switch.avatar_sql(conn)}, "
            f"{switch.avatar_sql(conn, 'banner_url')}, archived_at, "
            "off_at IS NOT NULL AS off "
            f"FROM channels WHERE {where} ORDER BY created_at, id",
            params,
        )
    ]
    for channel in channels:
        channel["off"] = bool(channel["off"])
        channel["email_suggestion"] = _first_email(channel["description"])
    by_id = {channel["id"]: channel for channel in channels}
    if by_id:
        connections = studio.connection_states(conn)
        instagram_states = instagram.states(conn)
        marks = ",".join("?" * len(by_id))
        archived = "" if include_archived else "AND archived_at IS NULL"
        for row in conn.execute(
            "SELECT id, channel_id, platform, platform_id, handle, url, archived_at FROM accounts "
            f"WHERE channel_id IN ({marks}) {archived} ORDER BY platform",
            list(by_id),
        ):
            account = dict(row)
            account["google"] = (
                connections.get(account["id"], {"connected": False})
                if account["platform"] == "youtube"
                else None
            )
            if account["id"] in instagram_states:
                account["instagram"] = instagram_states[account["id"]]
            by_id[account.pop("channel_id")]["accounts"].append(account)
        for channel_id, states in features.enabled_for_many(conn, list(by_id)).items():
            by_id[channel_id]["features"] = states
    return channels


def _link_account(
    conn: sqlite3.Connection,
    channel_id: int,
    platform: str,
    *,
    platform_id: str | None,
    handle: str | None,
    url: str,
) -> None:
    """Attach an account to a channel, found by platform ID (or by handle while pending).

    An account already known but attached to no channel is reused, so its history stays.
    Adding it again also restores it if it was archived.
    """
    if platform_id is not None:
        key = "platform_id = ?", platform_id
    elif platform in ("instagram", "tiktok"):
        # A connected account has its ID by now: a pasted link still has to find it.
        key = "lower(handle) = lower(?)", handle
    else:
        key = "platform_id IS NULL AND handle = ?", handle
    existing = conn.execute(
        "SELECT accounts.id, accounts.channel_id, channels.name, channels.archived_at "
        "FROM accounts "
        "LEFT JOIN channels ON channels.id = accounts.channel_id "
        f"WHERE platform = ? AND {key[0]}",
        (platform, key[1]),
    ).fetchone()
    if existing is not None and existing["channel_id"] == channel_id:
        raise _bad_request(
            f"{platform}_url",
            f"This {PLATFORM_LABELS[platform]} account is archived on this channel. "
            "Restore it from the channel's menu.",
            status=409,
        )
    if existing is not None and existing["name"] is not None:
        archived = "archived " if existing["archived_at"] else ""
        raise _bad_request(
            f"{platform}_url",
            f"This {PLATFORM_LABELS[platform]} account already belongs to the {archived}channel "
            f"{existing['name']}.",
            status=409,
        )
    if existing is not None:
        conn.execute(
            "UPDATE accounts SET channel_id = ?, handle = ?, url = ?, archived_at = NULL "
            "WHERE id = ?",
            (channel_id, handle, url, existing["id"]),
        )
    else:
        conn.execute(
            "INSERT INTO accounts (channel_id, platform, platform_id, handle, url) "
            "VALUES (?, ?, ?, ?, ?)",
            (channel_id, platform, platform_id, handle, url),
        )


def _link_youtube(conn: sqlite3.Connection, channel_id: int, found: youtube.YouTubeChannel) -> None:
    url = (
        f"https://www.youtube.com/{found.handle}"
        if found.handle
        else f"https://www.youtube.com/channel/{found.channel_id}"
    )
    _link_account(
        conn, channel_id, "youtube", platform_id=found.channel_id, handle=found.handle, url=url
    )


VIDEOS_PER_PAGE = 50
# Figures about the last 24 hours, hidden once the last refresh is too old to speak of them.
_FRESH = (
    f"videos.synced_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-{history.STALE_AFTER} seconds')"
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


def _video_channels(conn: sqlite3.Connection) -> list[dict]:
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
        "WHERE accounts.platform_id IS NOT NULL "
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


def _auto_refresh_status(conn: sqlite3.Connection, settings: Settings) -> dict:
    """Whether stats refresh on their own, how the last automatic run went, and the next one."""
    settings = connections.effective(conn, settings)
    youtube_on = switch.network_on(conn, "youtube")  # the refresh told of here is YouTube's
    enabled = youtube_on and settings.auto_refresh and bool(settings.youtube_api_key)
    off_reason = None
    if not youtube_on:
        pass
    elif not settings.auto_refresh:
        off_reason = "VIEWFLARE_AUTO_REFRESH is off in the .env file."
    elif not settings.youtube_api_key:
        off_reason = "Add your YouTube key in Settings, under Connections."
    return {
        "enabled": enabled,
        "off_reason": off_reason,
        "last_run": scheduler.last_run(conn),
        "next_run_at": scheduler.next_run_at(conn).strftime("%Y-%m-%dT%H:%M:%SZ")
        if enabled
        else None,
    }


def _video_url(platform: str, handle: str | None, platform_id: str) -> str | None:
    """The post on its network; None when its address is not known (Instagram)."""
    if platform == "youtube":
        return f"https://www.youtube.com/watch?v={platform_id}"
    if platform == "tiktok" and handle:
        return f"https://www.tiktok.com/{handle}/video/{platform_id}"
    return None


def _list_videos(conn: sqlite3.Connection, query: VideoQuery, settings: Settings) -> dict:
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
        f"videos.account_id IN ({','.join('?' * len(account_ids)) or 'NULL'})",
        "videos.removed_at IS NULL",
    ]
    params: list = list(account_ids)
    if query.video_id is not None:
        where.append("videos.id = ?")
        params.append(query.video_id)
    if query.q.strip():
        escaped = query.q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where.append("videos.title LIKE ? ESCAPE '\\'")
        params.append(f"%{escaped}%")
    if query.period != "all":
        where.append("videos.published_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)")
        params.append(f"-{VIDEO_PERIODS[query.period]} days")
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
        where.append(f"videos.id IN ({','.join('?' * len(chips[query.show])) or 'NULL'})")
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
        f"videos.published_at {direction}, videos.id {direction} LIMIT ? OFFSET ?",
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
        "quota": {"used": videos.quota_used(conn), "limit": videos.DAILY_QUOTA},
        "auto_refresh": _auto_refresh_status(conn, settings),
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


# Built by `npm run build` in frontend/; absent in a source checkout until then.
WEB_DIR = Path(__file__).parent / "web"


def create_app(settings: Settings | None = None, web_dir: Path = WEB_DIR) -> FastAPI:
    settings = settings or load_settings()
    if not settings.secret_key:
        # No key in .env: keep one in a file next to the database, created on first start.
        try:
            key = load_or_create_key(settings.db_path.parent)
        except VaultError as exc:
            raise SystemExit(f"ViewFlare cannot start: {exc}") from None
        settings = dataclasses.replace(settings, secret_key=key)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        init_db(settings.db_path, dev_mode=settings.dev_mode)
        refresher = None
        if settings.auto_refresh:
            # Always started: Google and the mailbox can be set up in Settings later on.
            refresher = scheduler.AutoRefresh(settings.db_path, settings.youtube_api_key, settings)
            refresher.start()
        try:
            yield
        finally:
            if refresher:
                refresher.stop()

    app = FastAPI(
        title="ViewFlare",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.settings = settings

    @app.middleware("http")
    async def this_computer_only(request: Request, call_next):
        """On a local-only app, refuse an API call made under a foreign host name.

        ViewFlare has no login: without this, a web site whose name is rebound to 127.0.0.1
        could read the data. /api/health holds no data and stays open to healthchecks.
        """
        # The routed path: `request.url` is rebuilt from the Host header being checked.
        path = request.scope["path"].removeprefix(request.scope.get("root_path", ""))
        if (
            settings.is_local_only
            and (path == "/api" or path.startswith("/api/"))
            and path != "/api/health"
            and not _is_loopback_host_header(request.headers.get("host", ""))
        ):
            error = {"field": None, "message": "ViewFlare only answers on this computer."}
            return JSONResponse({"detail": error}, status_code=403)
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        """Same answer as FastAPI's, minus the submitted values: a form may hold a password."""
        path = request.url.path
        if not (path.startswith("/api/connections") or path.endswith("/instagram")):
            return await request_validation_exception_handler(request, exc)
        errors = [
            {"loc": e.get("loc"), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()
        ]
        return JSONResponse({"detail": errors}, status_code=422)

    def current(conn: sqlite3.Connection) -> Settings:
        """The settings now: `.env` values, else the ones saved in Settings > Connections."""
        return connections.effective(conn, settings)

    def same_site_only(request: Request) -> None:
        """Refuse changes that come from another web page.

        A browser's Origin must be the app itself; the Host of a local-only app is already
        checked for every API route.
        """
        if request.headers.get("sec-fetch-site") == "cross-site":
            raise _bad_request(None, "This request came from another web page.", status=403)
        origin = request.headers.get("origin")
        if origin is not None and urlparse(origin).netloc != request.headers.get("host", ""):
            raise _bad_request(None, "This request came from another web page.", status=403)

    def need_network(conn: sqlite3.Connection, network: str, field: str | None = None) -> None:
        """Refuse what would call a network that is off."""
        if not switch.network_on(conn, network):
            label = PLATFORM_LABELS[network]
            raise _bad_request(field, f"{label} is turned off in Settings.", status=409)

    def youtube_figures(build: Callable[[sqlite3.Connection], list]) -> dict:
        """What one of the YouTube-only reads answers: no channel while YouTube is off."""
        conn = connect(settings.db_path)
        try:
            conn.execute("BEGIN")  # Keep the figures of one answer in one snapshot.
            return {"channels": build(conn) if switch.network_on(conn, "youtube") else []}
        finally:
            conn.close()

    api = APIRouter(prefix="/api")
    mail = emails.Reader()

    @api.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @api.get("/channels")
    def channels(include_archived: bool = False) -> list[dict]:
        """Channels with their accounts, oldest first. Archived ones only when asked for."""
        conn = connect(settings.db_path)
        try:
            return _list_channels(conn, include_archived=include_archived)
        finally:
            conn.close()

    @api.patch("/channels/{channel_id}")
    def update_channel(channel_id: int, update: ChannelUpdate) -> dict:
        """Rename, archive or restore a channel. Its accounts and their history stay linked."""
        name = update.name.strip() if update.name is not None else None
        if update.name is not None:
            if not name:
                raise _bad_request("name", "Give the channel a name.")
            if len(name) > 100:
                raise _bad_request("name", "Keep the name under 100 characters.")
        alias = update.email_alias.strip() if update.email_alias is not None else None
        if alias and not _is_email(alias):
            raise _bad_request("email_alias", "This is not an email address.")
        conn = connect(settings.db_path)
        try:
            with conn:
                if (
                    conn.execute("SELECT 1 FROM channels WHERE id = ?", (channel_id,)).fetchone()
                    is None
                ):
                    raise _bad_request(None, "This channel no longer exists.", status=404)
                if name is not None:
                    conn.execute("UPDATE channels SET name = ? WHERE id = ?", (name, channel_id))
                if alias is not None:
                    # A new address means a new count: drop the old one until the next check.
                    conn.execute(
                        "UPDATE channels SET email_alias = ?, emails_unread = NULL, "
                        "emails_checked_at = NULL WHERE id = ?",
                        (alias or None, channel_id),
                    )
                if update.archived is not None:
                    conn.execute(
                        "UPDATE channels SET archived_at = "
                        "CASE WHEN ? THEN coalesce(archived_at, datetime('now')) END WHERE id = ?",
                        (update.archived, channel_id),
                    )
            return _list_channels(conn, channel_id, include_archived=True)[0]
        finally:
            conn.close()

    @api.put("/channels/{channel_id}/switch", dependencies=[Depends(same_site_only)])
    def switch_channel(channel_id: int, update: SwitchUpdate) -> dict:
        """Turn a channel on or off. Its figures keep being recorded either way."""
        conn = connect(settings.db_path)
        try:
            with conn:
                if (
                    conn.execute("SELECT 1 FROM channels WHERE id = ?", (channel_id,)).fetchone()
                    is None
                ):
                    raise _bad_request(None, "This channel no longer exists.", status=404)
                switch.set_on(conn, channel_id, update.on)
            return _list_channels(conn, channel_id, include_archived=True)[0]
        finally:
            conn.close()

    @api.get("/features")
    def list_features() -> list[dict]:
        """Every optional feature a channel can switch on or off, of the networks in use."""
        conn = connect(settings.db_path)
        try:
            youtube_on = switch.network_on(conn, "youtube")
        finally:
            conn.close()
        return [
            {"key": f.key, "label": f.label, "description": f.description}
            for f in features.REGISTRY.values()
            if youtube_on or f.key in features.ANY_NETWORK
        ]

    def _networks(conn: sqlite3.Connection) -> list[dict]:
        off = switch.off_networks(conn)
        return [{"id": n, "on": n not in off} for n in switch.switchable(conn)]

    @api.get("/networks")
    def list_networks() -> list[dict]:
        """The networks Settings can turn on or off, and which are on."""
        conn = connect(settings.db_path)
        try:
            return _networks(conn)
        finally:
            conn.close()

    @api.put("/networks/{network}", dependencies=[Depends(same_site_only)])
    def switch_network(
        network: Literal["youtube", "instagram", "tiktok"], update: NetworkUpdate
    ) -> list[dict]:
        """Turn a network on or off for the whole app. Nothing is deleted."""
        conn = connect(settings.db_path)
        try:
            if not switch.set_network(conn, network, update.on):
                raise _bad_request(None, "Keep at least one network on.", status=409)
            return _networks(conn)
        finally:
            conn.close()

    @api.get("/channels/{channel_id}/features")
    def get_channel_features(channel_id: int) -> dict[str, bool]:
        """Which features are on for a channel. A feature nobody switched is on."""
        conn = connect(settings.db_path)
        try:
            if (
                conn.execute("SELECT 1 FROM channels WHERE id = ?", (channel_id,)).fetchone()
                is None
            ):
                raise _bad_request(None, "This channel no longer exists.", status=404)
            return features.enabled_for(conn, channel_id)
        finally:
            conn.close()

    @api.patch("/channels/{channel_id}/features")
    def update_channel_features(channel_id: int, update: FeatureUpdate) -> dict[str, bool]:
        """Switch features on or off for a channel; returns the state of all of them."""
        unknown = sorted(set(update.features) - set(features.REGISTRY))
        if unknown:
            raise _bad_request("features", f"Unknown feature: {unknown[0]}.")
        conn = connect(settings.db_path)
        try:
            with conn:
                if (
                    conn.execute("SELECT 1 FROM channels WHERE id = ?", (channel_id,)).fetchone()
                    is None
                ):
                    raise _bad_request(None, "This channel no longer exists.", status=404)
                features.set_enabled(conn, channel_id, update.features)
            return features.enabled_for(conn, channel_id)
        finally:
            conn.close()

    @api.patch("/accounts/{account_id}")
    def update_account(account_id: int, update: AccountUpdate) -> dict:
        """Move an account to another channel, or archive or restore it.

        The account row, found by its ID and keyed by (platform, platform_id), is never
        recreated, so every statistic recorded for it stays attached.
        """
        conn = connect(settings.db_path)
        try:
            with conn:
                if (
                    conn.execute("SELECT 1 FROM accounts WHERE id = ?", (account_id,)).fetchone()
                    is None
                ):
                    raise _bad_request(None, "This account no longer exists.", status=404)
                if update.channel_id is not None:
                    target = conn.execute(
                        "SELECT archived_at FROM channels WHERE id = ?", (update.channel_id,)
                    ).fetchone()
                    if target is None:
                        raise _bad_request("channel_id", "This channel no longer exists.", 404)
                    if target["archived_at"] is not None:
                        raise _bad_request(
                            "channel_id",
                            "Restore this channel before moving an account to it.",
                            409,
                        )
                    conn.execute(
                        "UPDATE accounts SET channel_id = ? WHERE id = ?",
                        (update.channel_id, account_id),
                    )
                if update.archived is not None:
                    conn.execute(
                        "UPDATE accounts SET archived_at = "
                        "CASE WHEN ? THEN coalesce(archived_at, datetime('now')) END WHERE id = ?",
                        (update.archived, account_id),
                    )
            row = conn.execute(
                "SELECT id, channel_id, platform, platform_id, handle, url, archived_at "
                "FROM accounts WHERE id = ?",
                (account_id,),
            ).fetchone()
            return dict(row)
        finally:
            conn.close()

    @api.post("/channels/{channel_id}/google/connect", dependencies=[Depends(same_site_only)])
    def google_connect(channel_id: int) -> dict[str, str]:
        """Start Google sign-in for a channel's YouTube account: returns the URL to open."""
        conn = connect(settings.db_path)
        try:
            if (
                conn.execute("SELECT 1 FROM channels WHERE id = ?", (channel_id,)).fetchone()
                is None
            ):
                raise _bad_request(None, "This channel no longer exists.", status=404)
            need_network(conn, "youtube")
            try:
                return {"url": studio.begin_connect(conn, current(conn), channel_id)}
            except studio.StudioError as exc:
                raise _bad_request(None, str(exc), status=400) from exc
        finally:
            conn.close()

    @api.post("/google/connect", dependencies=[Depends(same_site_only)])
    def google_connect_new() -> dict[str, str]:
        """Start Google sign-in to add a channel: Google's user picks which one."""
        conn = connect(settings.db_path)
        try:
            need_network(conn, "youtube")
            try:
                return {"url": studio.begin_connect_new(conn, current(conn))}
            except studio.StudioError as exc:
                raise _bad_request(None, str(exc), status=400) from exc
        finally:
            conn.close()

    @api.delete("/channels/{channel_id}/google", dependencies=[Depends(same_site_only)])
    def google_disconnect(channel_id: int) -> dict[str, bool]:
        """Forget a channel's Google connection and the Studio figures it fetched."""
        conn = connect(settings.db_path)
        try:
            need_network(conn, "youtube")  # disconnecting tells Google
            studio.disconnect(conn, settings, channel_id)
            return {"connected": False}
        finally:
            conn.close()

    @api.post("/channels/{channel_id}/revenue/connect", dependencies=[Depends(same_site_only)])
    def revenue_connect(channel_id: int) -> dict[str, str]:
        """Ask Google for read-only revenue access on top of a channel's connection."""
        conn = connect(settings.db_path)
        try:
            need_network(conn, "youtube")
            try:
                return {"url": studio.begin_revenue(conn, current(conn), channel_id)}
            except studio.StudioError as exc:
                raise _bad_request(None, str(exc), status=400) from exc
        finally:
            conn.close()

    def _need_channel(conn: sqlite3.Connection, channel_id: int) -> None:
        if conn.execute("SELECT 1 FROM channels WHERE id = ?", (channel_id,)).fetchone() is None:
            raise _bad_request(None, "This channel no longer exists.", status=404)

    @api.get("/channels/{channel_id}/rpm")
    def get_rpm(channel_id: int) -> dict:
        conn = connect(settings.db_path)
        try:
            _need_channel(conn, channel_id)
            return money.typed_rpm(conn, channel_id)
        finally:
            conn.close()

    @api.put("/channels/{channel_id}/rpm", dependencies=[Depends(same_site_only)])
    def put_rpm(channel_id: int, update: RpmUpdate) -> dict:
        conn = connect(settings.db_path)
        try:
            _need_channel(conn, channel_id)
            ranges = {
                kind: (value.low, value.high)
                for kind, value in (("video", update.video), ("short", update.short))
            }
            try:
                money.set_rpm(conn, channel_id, update.currency, ranges)
            except money.RpmError as exc:
                raise _bad_request(exc.field, str(exc)) from exc
            return money.typed_rpm(conn, channel_id)
        finally:
            conn.close()

    @api.get("/money")
    def get_money(channel_id: int | None = None, period: Literal["7", "28", "90"] = "28") -> dict:
        """Real or estimated revenue and Partner Program progress. Reads the database only."""
        return youtube_figures(lambda conn: money.build(conn, int(period), channel_id))

    @api.get("/google/callback", include_in_schema=False)
    def google_callback(state: str = "", code: str = "", error: str = "") -> RedirectResponse:
        """Where Google sends the browser back. Always ends on Settings with a fixed outcome
        word, so no text from the address ever reaches the page."""
        conn = connect(settings.db_path)
        added_to = None
        try:
            revenue = conn.execute(
                "SELECT accounts.id, accounts.channel_id FROM google_oauth_states s "
                "JOIN accounts ON accounts.id = s.account_id "
                "WHERE s.state = ? AND s.intent = 'revenue'",
                (state,),
            ).fetchone()
            # YouTube turned off since the sign-in started: drop it, without calling Google.
            if error or not code or not state or not switch.network_on(conn, "youtube"):
                # Drop the state if we know it, so an abandoned sign-in leaves nothing.
                if state:
                    with conn:
                        conn.execute("DELETE FROM google_oauth_states WHERE state = ?", (state,))
                # Google answers access_denied both when the user says no and when the project
                # is still in Testing: say so, as the second is the common one at setup.
                outcome = "blocked" if error == "access_denied" else "denied"
            else:
                try:
                    outcome, added_to = studio.finish_connect(conn, current(conn), state, code)
                    # Connected all the same if this fails; the next refresh retries.
                    with contextlib.suppress(Exception):
                        if revenue is None:
                            studio.sync_all(conn, current(conn), force=True)
                            schedule.sync_all(conn, current(conn))
                        else:
                            money.sync_all(
                                conn, current(conn), force=True, account_id=revenue["id"]
                            )
                except studio.StudioError as exc:
                    outcome = exc.code
        finally:
            conn.close()
        if revenue is not None:  # back to where it was asked from
            return RedirectResponse(
                f"/#/channels/{revenue['channel_id']}?tab=money&revenue={outcome}",
                status_code=303,
            )
        # The page goes on with the channel just added, or given its YouTube account.
        channel = f"&channel={added_to}" if outcome in ("added", "linked") else ""
        return RedirectResponse(f"/#/settings?google={outcome}{channel}", status_code=303)

    # --- Settings > Connections ----------------------------------------------------------

    def _connections(conn: sqlite3.Connection) -> dict:
        return connections.status(conn, settings)

    def _not_from_env(source: str | None) -> None:
        if source == "env":
            raise _bad_request(None, "This is set in the .env file: change it there.", status=409)

    def local_changes_only(request: Request) -> None:
        """Secrets are only entered on this computer: ViewFlare has no login to protect them."""
        same_site_only(request)
        if not settings.is_local_only:
            raise _bad_request(
                None, "Set this up on the computer running ViewFlare, or in .env.", status=403
            )

    @api.post("/channels/instagram", dependencies=[Depends(local_changes_only)])
    def instagram_create(body: InstagramToken, background: BackgroundTasks) -> dict:
        """Create a channel from a token of the user's Meta app, connected in one go."""
        return _connect_instagram(None, body, background)

    @api.post("/channels/{channel_id}/instagram", dependencies=[Depends(local_changes_only)])
    def instagram_connect(
        channel_id: int, body: InstagramToken, background: BackgroundTasks
    ) -> dict:
        """Connect a channel's Instagram account with a token from the user's Meta app."""
        return _connect_instagram(channel_id, body, background)

    def _connect_instagram(
        channel_id: int | None, body: InstagramToken, background: BackgroundTasks
    ) -> dict:
        conn = connect(settings.db_path)
        try:
            if channel_id is not None:
                _need_channel(conn, channel_id)
            try:
                channel_id, account_ids = instagram.connect(
                    conn, current(conn), channel_id, body.token, body.user_id
                )
            except instagram.SeveralAccounts as several:
                return {"connected": False, "choose": several.accounts}
            except instagram.ConnectError as exc:
                raise _bad_request("token", str(exc)) from exc
            channel = _list_channels(conn, channel_id)
        finally:
            conn.close()
        for account_id in account_ids:
            background.add_task(_first_instagram_sync, account_id)
        return {"connected": True, "channel": channel[0] if channel else None}

    def _first_instagram_sync(account_id: int) -> None:
        conn = connect(settings.db_path)
        try:
            instagram.sync_all(conn, current(conn), account_id)  # errors are kept per account
        finally:
            conn.close()

    @api.delete("/accounts/{account_id}/instagram", dependencies=[Depends(same_site_only)])
    def instagram_disconnect(account_id: int) -> dict[str, bool]:
        """Forget an Instagram token. The posts and their history stay."""
        conn = connect(settings.db_path)
        try:
            instagram.disconnect(conn, account_id)
            return {"connected": False}
        finally:
            conn.close()

    @api.get("/connections", dependencies=[Depends(same_site_only)])
    def get_connections() -> dict:
        """State and non-secret fields of Google and the mailbox. Never a secret."""
        conn = connect(settings.db_path)
        try:
            return _connections(conn)
        finally:
            conn.close()

    def _save_google(client_id: str, client_secret: str) -> dict:
        _not_from_env(connections.google_source(settings))
        conn = connect(settings.db_path)
        try:
            values = {"google_client_id": client_id, "google_client_secret": client_secret}
            connections.save(conn, settings, values)
            return _connections(conn)
        finally:
            conn.close()

    @api.put("/connections/google", dependencies=[Depends(local_changes_only)])
    def put_google(client: GoogleClient) -> dict:
        """Save the Google OAuth client pasted in the form."""
        try:
            client_id, client_secret = connections.clean_google(
                client.client_id, client.client_secret
            )
        except connections.SetupError as exc:
            raise _bad_request("client_id", str(exc)) from exc
        return _save_google(client_id, client_secret)

    @api.post("/connections/google/file", dependencies=[Depends(local_changes_only)])
    async def post_google_file(request: Request) -> dict:
        """Save the client file downloaded from Google (the raw JSON is the request body)."""
        limit = connections.MAX_CLIENT_FILE_BYTES
        too_big = "This file is too big to be the one Google gave you."
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > limit:
            raise _bad_request(None, too_big, 413)
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > limit:
                raise _bad_request(None, too_big, 413)
        try:
            client_id, client_secret = connections.parse_client_file(bytes(body))
        except connections.SetupError as exc:
            raise _bad_request(None, str(exc)) from exc
        return _save_google(client_id, client_secret)

    @api.delete("/connections/google", dependencies=[Depends(local_changes_only)])
    def delete_google() -> dict:
        """Forget the Google client saved in the app. Channels must be connected again."""
        _not_from_env(connections.google_source(settings))
        conn = connect(settings.db_path)
        try:
            connections.forget(conn, connections.GOOGLE_KEYS)
            return _connections(conn)
        finally:
            conn.close()

    # When a key was last tested: one test every few seconds at most.
    last_key_test = [float("-inf")]

    @api.put("/connections/youtube", dependencies=[Depends(local_changes_only)])
    def put_youtube(key: YouTubeKey) -> dict:
        """Test a YouTube Data API key with one cheap call (one quota unit), save it if it works."""
        _not_from_env("env" if settings.youtube_api_key else None)
        try:
            api_key = connections.clean_api_key(key.api_key)
        except connections.SetupError as exc:
            raise _bad_request("api_key", str(exc)) from exc
        now = time.monotonic()
        if now - last_key_test[0] < KEY_TEST_COOLDOWN_SECONDS:
            raise _bad_request("api_key", "Wait a few seconds, then try again.", status=429)
        last_key_test[0] = now
        conn = connect(settings.db_path)
        try:
            need_network(conn, "youtube", "api_key")
            if videos.quota_used(conn) >= videos.DAILY_QUOTA:
                raise _bad_request(
                    "api_key", "The YouTube quota of today is used up. Try again tomorrow.", 429
                )
            videos.record_usage(conn, 1)  # a failed call costs quota too
            try:
                youtube.check_key(api_key)
            except youtube.YouTubeError as exc:
                raise _bad_request("api_key", str(exc), status=400) from exc
            try:
                connections.save(conn, settings, {"youtube_api_key": api_key})
            except connections.SetupError as exc:
                raise _bad_request("api_key", str(exc), status=400) from exc
            return _connections(conn)
        finally:
            conn.close()

    @api.delete("/connections/youtube", dependencies=[Depends(local_changes_only)])
    def delete_youtube() -> dict:
        """Forget the YouTube key saved in the app."""
        _not_from_env("env" if settings.youtube_api_key else None)
        conn = connect(settings.db_path)
        try:
            connections.forget(conn, connections.YOUTUBE_KEYS)
            return _connections(conn)
        finally:
            conn.close()

    @api.post("/connections/setup/apis", dependencies=[Depends(local_changes_only)])
    def post_apis_enabled() -> dict:
        """The user says the three Google APIs are turned on (step 1 of the assistant)."""
        conn = connect(settings.db_path)
        try:
            connections.save(conn, settings, {connections.APIS_FLAG: "1"})
            return _connections(conn)
        finally:
            conn.close()

    @api.post("/connections/mailbox", dependencies=[Depends(local_changes_only)])
    def post_mailbox(login: MailboxLogin) -> dict:
        """Test the mailbox (sign in, open INBOX read-only) and save it when that works."""
        _not_from_env(connections.imap_source(settings))
        conn = connect(settings.db_path)
        try:
            try:
                user, host, port = connections.clean_mailbox(login.user, login.host, login.port)
            except connections.SetupError as exc:
                raise _bad_request("user", str(exc)) from exc
            stored = connections.read_stored(conn, settings)
            # A saved password is only reused for the server and account it was saved for.
            same_target = (
                stored.get("imap_host"),
                stored.get("imap_port"),
                stored.get("imap_user"),
            ) == (
                host,
                str(port),
                user,
            )
            password = login.password or (stored.get("imap_password", "") if same_target else "")
            if not password:
                raise _bad_request("password", "Enter the password of the mailbox.")
            try:
                emails.check_mailbox(host, port, user, password)
            except emails.EmailError as exc:
                raise _bad_request(None, str(exc), status=400) from exc
            connections.save(
                conn,
                settings,
                {
                    "imap_host": host,
                    "imap_port": str(port),
                    "imap_user": user,
                    "imap_password": password,
                },
            )
            with conn:  # read the mailbox again soon, and drop an old error
                conn.execute("DELETE FROM job_runs WHERE job = ?", (emails.JOB,))
            return _connections(conn)
        finally:
            conn.close()

    @api.delete("/connections/mailbox", dependencies=[Depends(local_changes_only)])
    def delete_mailbox() -> dict:
        """Forget the mailbox saved in the app."""
        _not_from_env(connections.imap_source(settings))
        conn = connect(settings.db_path)
        try:
            connections.forget(conn, connections.IMAP_KEYS)
            with conn:
                conn.execute("DELETE FROM job_runs WHERE job = ?", (emails.JOB,))
            return _connections(conn)
        finally:
            conn.close()

    @api.put("/connections/discord", dependencies=[Depends(local_changes_only)])
    def put_discord(setup: DiscordSetup) -> dict:
        """Save the webhook URL and the time of the daily summary. Sends nothing."""
        conn = connect(settings.db_path)
        try:
            try:
                time_of_day = discord.clean_time(setup.time)
            except discord.SetupError as exc:
                raise _bad_request("time", str(exc)) from exc
            values = {"discord_time": time_of_day}
            if setup.webhook_url.strip():
                _not_from_env("env" if settings.discord_webhook_url else None)
                try:
                    values["discord_webhook_url"] = discord.clean_webhook(setup.webhook_url)
                except discord.SetupError as exc:
                    raise _bad_request("webhook_url", str(exc)) from exc
            elif not current(conn).discord_webhook_url:
                raise _bad_request("webhook_url", "Paste the webhook URL copied from Discord.")
            connections.save(conn, settings, values)
            return _connections(conn)
        finally:
            conn.close()

    @api.delete("/connections/discord", dependencies=[Depends(local_changes_only)])
    def delete_discord() -> dict:
        """Forget the Discord webhook saved in the app: no more daily summary."""
        _not_from_env("env" if settings.discord_webhook_url else None)
        conn = connect(settings.db_path)
        try:
            connections.forget(conn, ("discord_webhook_url",))
            with conn:
                conn.execute("DELETE FROM job_runs WHERE job = ?", (discord.JOB,))
            return _connections(conn)
        finally:
            conn.close()

    last_discord_test = [float("-inf")]

    @api.post("/connections/discord/test", dependencies=[Depends(local_changes_only)])
    def test_discord(test: DiscordTest) -> dict[str, bool]:
        """Send today's summary now, marked as a test, to the typed or the saved webhook."""
        conn = connect(settings.db_path)
        try:
            if test.webhook_url.strip():
                try:
                    url = discord.clean_webhook(test.webhook_url)
                except discord.SetupError as exc:
                    raise _bad_request("webhook_url", str(exc)) from exc
            else:
                url = current(conn).discord_webhook_url
                if not url:
                    raise _bad_request("webhook_url", "Paste the webhook URL copied from Discord.")
            now = time.monotonic()
            if now - last_discord_test[0] < KEY_TEST_COOLDOWN_SECONDS:
                raise _bad_request(None, "Wait a few seconds, then try again.", status=429)
            last_discord_test[0] = now
            text = discord.preview(conn, note="*Test from ViewFlare*")["text"]
            try:
                discord.send(url, text)
            except discord.DiscordError as exc:
                raise _bad_request(None, str(exc), status=400) from exc
            return {"sent": True}
        finally:
            conn.close()

    @api.get("/summary")
    def get_summary() -> dict:
        """Today's summary, the same one Discord gets. Reads the database only."""
        conn = connect(settings.db_path)
        try:
            return discord.preview(conn)
        finally:
            conn.close()

    def _fetch_youtube(ref) -> youtube.YouTubeChannel:
        conn = connect(settings.db_path)
        try:
            need_network(conn, "youtube", "youtube_url")
            api_key = current(conn).youtube_api_key
            if not api_key:
                raise _bad_request(
                    "youtube_url",
                    "Add your YouTube key in Settings, under Connections.",
                    status=400,
                )
            videos.record_usage(conn, 1)
        finally:
            conn.close()
        try:
            found = youtube.fetch_channel(ref, api_key)
        except youtube.YouTubeError as exc:
            raise _bad_request("youtube_url", str(exc), status=502) from exc
        if found is None:
            raise _bad_request("youtube_url", "No YouTube channel found at this link.")
        return found

    @api.post("/channels/{channel_id}/youtube", dependencies=[Depends(same_site_only)])
    def add_youtube(channel_id: int, link: YouTubeLink) -> dict:
        """Add a YouTube account to a channel that has none, from its link (public stats)."""
        try:
            ref = parse_youtube(link.youtube_url)
        except LinkError as exc:
            raise _bad_request("youtube_url", str(exc)) from exc
        conn = connect(settings.db_path)
        try:
            _need_channel(conn, channel_id)
        finally:
            conn.close()
        found = _fetch_youtube(ref)
        conn = connect(settings.db_path)
        try:
            with conn:
                if studio.youtube_account(conn, channel_id) is not None:
                    raise _bad_request(
                        "youtube_url", "This channel already has a YouTube account.", status=409
                    )
                _link_youtube(conn, channel_id, found)
                studio.fill_channel(conn, channel_id, found)
            return _list_channels(conn, channel_id, include_archived=True)[0]
        except sqlite3.IntegrityError as exc:
            raise _bad_request(
                "youtube_url",
                "This account was just added to another channel.",
                status=409,
            ) from exc
        finally:
            conn.close()

    @api.post("/channels", status_code=201)
    def create_channel(new: NewChannel) -> dict:
        """Create a channel from its links. YouTube details are fetched from the YouTube API."""
        try:
            yt_ref = parse_youtube(new.youtube_url) if new.youtube_url else None
        except LinkError as exc:
            raise _bad_request("youtube_url", str(exc)) from exc
        try:
            tiktok = parse_tiktok(new.tiktok_url).lower() if new.tiktok_url else None
        except LinkError as exc:
            raise _bad_request("tiktok_url", str(exc)) from exc
        try:
            instagram = parse_instagram(new.instagram_url).lower() if new.instagram_url else None
        except LinkError as exc:
            raise _bad_request("instagram_url", str(exc)) from exc

        if not (yt_ref or tiktok or instagram):
            raise _bad_request(
                "youtube_url", "Paste at least one YouTube, TikTok or Instagram link."
            )
        if new.email_alias and not _is_email(new.email_alias):
            raise _bad_request("email_alias", "This is not an email address.")

        yt = _fetch_youtube(yt_ref) if yt_ref else None

        name = new.name or (yt.title if yt else None)
        if not name:
            raise _bad_request("name", "Give the channel a name.")
        if len(name) > 100:
            raise _bad_request("name", "Keep the name under 100 characters.")

        conn = connect(settings.db_path)
        try:
            with conn:  # one transaction: a conflict leaves nothing half-created
                channel_id = conn.execute(
                    "INSERT INTO channels (name, email_alias, description, avatar_url, banner_url) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        name,
                        new.email_alias,
                        yt.description if yt else None,
                        yt.avatar_url if yt else None,
                        yt.banner_url if yt else None,
                    ),
                ).lastrowid
                if yt:
                    _link_youtube(conn, channel_id, yt)
                if tiktok:
                    _link_account(
                        conn,
                        channel_id,
                        "tiktok",
                        platform_id=None,
                        handle=tiktok,
                        url=f"https://www.tiktok.com/{tiktok}",
                    )
                if instagram:
                    _link_account(
                        conn,
                        channel_id,
                        "instagram",
                        platform_id=None,
                        handle=instagram,
                        url=f"https://www.instagram.com/{instagram[1:]}/",
                    )
            return _list_channels(conn, channel_id)[0]
        except sqlite3.IntegrityError as exc:
            # Another request linked the same account between our check and our insert.
            raise _bad_request(
                "youtube_url" if yt else "tiktok_url" if tiktok else "instagram_url",
                "One of these accounts was just added to another channel.",
                status=409,
            ) from exc
        finally:
            conn.close()

    @api.get("/filter-channels")
    def filter_channels() -> list[dict]:
        """The channels of the shared filter. Reads the database only."""
        conn = connect(settings.db_path)
        try:
            now = int(datetime.now(UTC).timestamp())
            menu = overview.channel_menu(conn, _auto_refresh_status(conn, settings), now)
            found = networks.available(conn)
            return [channel | {"networks": found.get(channel["id"], [])} for channel in menu]
        finally:
            conn.close()

    @api.get("/overview")
    def get_overview(
        channel_id: int | None = None, period: Literal["7", "28", "90"] = "28"
    ) -> dict:
        """What the Overview page shows, computed from the stored videos and their history.

        Reads the database only: it never spends API quota.
        """
        conn = connect(settings.db_path)
        try:
            now = int(datetime.now(UTC).timestamp())
            status = _auto_refresh_status(conn, settings)
            data = overview.build(conn, status, now, channel_id, int(period))
            found = networks.summaries(conn, now, int(period))
            for card in data["channels"]:
                card["networks"] = found.get(card["id"], [])
            return data
        finally:
            conn.close()

    @api.get("/growth")
    def get_growth(channel_id: int | None = None, period: Literal["7", "28", "90"] = "28") -> dict:
        """Where each channel loses people, against its own past, and what to do next.

        Reads the database only: it never calls Google.
        """
        return youtube_figures(lambda conn: growth.build(conn, int(period), channel_id))

    @api.get("/insights")
    def get_insights() -> dict:
        """Channel and video diagnoses from stored metrics, without calling any platform."""
        now = int(datetime.now(UTC).timestamp())
        return youtube_figures(lambda conn: insights.build(conn, now))

    @api.get("/retention")
    def list_retention(
        video_id: Annotated[list[int], Query(max_length=200)] = [],  # noqa: B006
    ) -> dict:
        """The retention curves of the given videos, with their channels' state.

        Reads the database only: it never calls Google.
        """
        return youtube_figures(lambda conn: retention.list_curves(conn, video_id))

    @api.get("/comments")
    def list_comments(video_id: int | None = None) -> dict:
        """The comments to answer of every active channel, questions first.

        Reads the database only: it never spends API quota.
        """
        conn = connect(settings.db_path)
        try:
            return {"channels": comments.list_by_channel(conn, video_id)}
        finally:
            conn.close()

    @api.get("/emails", dependencies=[Depends(same_site_only)])
    def list_emails() -> dict:
        """Sender, subject and date of the unread emails of every channel, read from the
        mailbox (read-only) and never stored."""
        conn = connect(settings.db_path)
        try:
            return emails.inbox(conn, current(conn), mail)
        finally:
            conn.close()

    @api.get("/inbox-counts")
    def inbox_counts() -> dict[str, int | None]:
        """What waits for an answer, from the database only. None: not known."""
        conn = connect(settings.db_path)
        try:
            return {
                "comments": comments.waiting(conn),
                "emails": emails.stored_unread(conn, current(conn)),
            }
        finally:
            conn.close()

    @api.get("/search-terms")
    def list_search_terms() -> dict:
        """The YouTube searches that bring viewers, per channel and per video.

        Reads the database only: it never calls Google.
        """
        return youtube_figures(search_terms.list_by_channel)

    @api.get("/changes")
    def list_changes(video_id: int | None = None) -> dict:
        """The latest title and thumbnail changes of every channel, with the click-through
        rate before and after each.

        Reads the database only: it never spends API quota.
        """
        return youtube_figures(lambda conn: changes.list_by_channel(conn, video_id))

    @api.get("/traffic")
    def list_traffic() -> dict:
        """Where views come from, per channel and per video.

        Reads the database only: it never calls Google.
        """
        return youtube_figures(traffic.list_by_channel)

    @api.get("/videos")
    def list_videos(query: Annotated[VideoQuery, Query()]) -> dict:
        """One page of videos of every active YouTube account, filtered and sorted.

        Reads the database only: it never spends API quota.
        """
        conn = connect(settings.db_path)
        try:
            return _list_videos(conn, query, settings)
        finally:
            conn.close()

    @api.get("/videos/{video_id}/reach")
    def video_reach(video_id: int) -> dict:
        """Thumbnail impressions and click-through rate of one video, by traffic source.

        Reads the database only: it never calls Google.
        """
        conn = connect(settings.db_path)
        try:
            return traffic.reach_by_source(conn, video_id=video_id)
        finally:
            conn.close()

    @api.get("/calendar")
    def calendar(
        start: AwareDatetime,
        end: AwareDatetime,
        channel_id: int | None = None,
        network: Literal["youtube", "instagram", "tiktok"] | None = None,
    ) -> dict:
        """Published and scheduled releases from `start` up to `end`, at most two months.

        Reads the database only: it never spends API quota.
        """
        if not timedelta(0) < end - start <= timedelta(days=62):
            raise _bad_request("end", "Ask for two months at most.")
        conn = connect(settings.db_path)
        try:
            return releases.build(conn, start, end, channel_id, network)
        finally:
            conn.close()

    @api.post("/videos/refresh")
    def refresh_videos() -> dict:
        """Fetch every video's public stats from YouTube now, then list the newest."""
        conn = connect(settings.db_path)
        try:
            if switch.network_on(conn, "youtube"):
                api_key = current(conn).youtube_api_key
                if not api_key:
                    raise _bad_request(
                        None, "Add your YouTube key in Settings, under Connections.", status=400
                    )
                try:
                    videos.refresh_youtube_videos(conn, api_key)
                except videos.RefreshRunning as exc:
                    raise _bad_request(None, str(exc), status=409) from exc
                schedule.sync_all(conn, current(conn))  # errors are kept per account
                studio.sync_all(conn, current(conn), force=True)  # errors: see the connection
                traffic.sync_all(conn, current(conn), force=True)  # errors are kept per account
                channel_analytics.sync_all(conn, current(conn), force=True)  # same
                money.sync_all(conn, current(conn), force=True)  # same
                comments.sync_all(conn, api_key)  # errors are kept on the account
            return _list_videos(conn, VideoQuery(), settings)
        finally:
            conn.close()

    # Unknown API paths answer in JSON instead of falling through to the web interface.
    @api.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def unknown_api_path(path: str) -> None:
        raise HTTPException(status_code=404, detail=f"No API endpoint at /api/{path}")

    app.include_router(tiktok_router(settings, local_changes_only, same_site_only))
    app.include_router(api)
    if (web_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")
    return app
