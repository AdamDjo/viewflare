"""The web app: a JSON API under /api, and the built web interface at /."""

from __future__ import annotations

import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, field_validator

from viewflare import __version__, videos, youtube
from viewflare.config import Settings, load_settings
from viewflare.db import connect, init_db
from viewflare.links import LinkError, parse_instagram, parse_tiktok, parse_youtube

PLATFORM_LABELS = {"youtube": "YouTube", "tiktok": "TikTok", "instagram": "Instagram"}


def _is_email(text: str) -> bool:
    """A light check: one @, a dotted domain, no spaces. No regex, so no slow backtracking."""
    if len(text) > 254 or any(char.isspace() for char in text) or text.count("@") != 1:
        return False
    local, domain = text.split("@")
    return bool(local) and "." in domain.strip(".") and not domain.startswith(".")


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
    """Rename a channel, or archive (True) and restore (False) it. Omitted fields stay."""

    name: str | None = None
    archived: bool | None = None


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
            "SELECT id, name, email_alias, description, avatar_url, banner_url, archived_at "
            f"FROM channels WHERE {where} ORDER BY created_at, id",
            params,
        )
    ]
    by_id = {channel["id"]: channel for channel in channels}
    if by_id:
        marks = ",".join("?" * len(by_id))
        archived = "" if include_archived else "AND archived_at IS NULL"
        for row in conn.execute(
            "SELECT id, channel_id, platform, platform_id, handle, url, archived_at FROM accounts "
            f"WHERE channel_id IN ({marks}) {archived} ORDER BY platform",
            list(by_id),
        ):
            account = dict(row)
            by_id[account.pop("channel_id")]["accounts"].append(account)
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
    else:
        key = "platform_id IS NULL AND handle = ?", handle
    existing = conn.execute(
        "SELECT accounts.id, channels.name, channels.archived_at FROM accounts "
        "LEFT JOIN channels ON channels.id = accounts.channel_id "
        f"WHERE platform = ? AND {key[0]}",
        (platform, key[1]),
    ).fetchone()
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


def _list_videos(conn: sqlite3.Connection) -> dict:
    """Active channels that have a YouTube account, each with its videos newest first."""
    channels: dict[int, dict] = {}
    for row in conn.execute(
        "SELECT channels.id AS channel_id, channels.name, channels.avatar_url, accounts.id, "
        "accounts.handle, accounts.url, accounts.videos_synced_at, accounts.videos_error "
        "FROM accounts JOIN channels ON channels.id = accounts.channel_id "
        "WHERE accounts.platform = 'youtube' AND accounts.platform_id IS NOT NULL "
        "AND accounts.archived_at IS NULL AND channels.archived_at IS NULL "
        "ORDER BY channels.created_at, channels.id, accounts.id"
    ):
        account = dict(row)
        channel_id = account.pop("channel_id")
        channel = channels.setdefault(
            channel_id,
            {
                "id": channel_id,
                "name": account.pop("name"),
                "avatar_url": account.pop("avatar_url"),
                "accounts": [],
                "videos": [],
            },
        )
        account.pop("name", None)
        account.pop("avatar_url", None)
        channel["accounts"].append(account)

    by_account = {
        account["id"]: channel for channel in channels.values() for account in channel["accounts"]
    }
    if by_account:
        marks = ",".join("?" * len(by_account))
        for row in conn.execute(
            "SELECT id, account_id, platform_id, title, published_at, thumbnail_url, views, likes, "
            f"comments FROM videos WHERE account_id IN ({marks}) "
            "ORDER BY published_at DESC, id DESC",
            list(by_account),
        ):
            video = dict(row)
            video["url"] = f"https://www.youtube.com/watch?v={video['platform_id']}"
            by_account[video["account_id"]]["videos"].append(video)

    return {
        "quota": {"used": videos.quota_used(conn), "limit": videos.DAILY_QUOTA},
        "channels": list(channels.values()),
    }


# Built by `npm run build` in frontend/; absent in a source checkout until then.
WEB_DIR = Path(__file__).parent / "web"


def create_app(settings: Settings | None = None, web_dir: Path = WEB_DIR) -> FastAPI:
    settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        init_db(settings.db_path)
        yield

    app = FastAPI(
        title="ViewFlare",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.settings = settings

    api = APIRouter(prefix="/api")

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
                if update.archived is not None:
                    conn.execute(
                        "UPDATE channels SET archived_at = "
                        "CASE WHEN ? THEN coalesce(archived_at, datetime('now')) END WHERE id = ?",
                        (update.archived, channel_id),
                    )
            return _list_channels(conn, channel_id, include_archived=True)[0]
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

        yt = None
        if yt_ref:
            if not settings.youtube_api_key:
                raise _bad_request(
                    "youtube_url",
                    "Add a YouTube Data API key as YOUTUBE_API_KEY in the .env file, "
                    "then restart ViewFlare.",
                    status=400,
                )
            conn = connect(settings.db_path)
            try:
                videos.record_usage(conn, 1)
            finally:
                conn.close()
            try:
                yt = youtube.fetch_channel(yt_ref, settings.youtube_api_key)
            except youtube.YouTubeError as exc:
                raise _bad_request("youtube_url", str(exc), status=502) from exc
            if yt is None:
                raise _bad_request("youtube_url", "No YouTube channel found at this link.")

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
                    url = (
                        f"https://www.youtube.com/{yt.handle}"
                        if yt.handle
                        else f"https://www.youtube.com/channel/{yt.channel_id}"
                    )
                    _link_account(
                        conn,
                        channel_id,
                        "youtube",
                        platform_id=yt.channel_id,
                        handle=yt.handle,
                        url=url,
                    )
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

    @api.get("/videos")
    def list_videos() -> dict:
        """Videos of every active YouTube account, grouped by channel, newest first.

        Reads the database only: it never spends API quota.
        """
        conn = connect(settings.db_path)
        try:
            return _list_videos(conn)
        finally:
            conn.close()

    @api.post("/videos/refresh")
    def refresh_videos() -> dict:
        """Fetch every video's public stats from YouTube now, then list them."""
        if not settings.youtube_api_key:
            raise _bad_request(
                None,
                "Add a YouTube Data API key as YOUTUBE_API_KEY in the .env file, "
                "then restart ViewFlare.",
                status=400,
            )
        conn = connect(settings.db_path)
        try:
            try:
                videos.refresh_youtube_videos(conn, settings.youtube_api_key)
            except videos.RefreshRunning as exc:
                raise _bad_request(None, str(exc), status=409) from exc
            return _list_videos(conn)
        finally:
            conn.close()

    # Unknown API paths answer in JSON instead of falling through to the web interface.
    @api.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def unknown_api_path(path: str) -> None:
        raise HTTPException(status_code=404, detail=f"No API endpoint at /api/{path}")

    app.include_router(api)
    if (web_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")
    return app
