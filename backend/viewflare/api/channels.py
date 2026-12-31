"""Channels and their accounts: add, rename, archive, move, switch on or off."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from psycopg import IntegrityError

from viewflare.accounts.users import CurrentUser
from viewflare.api.deps import Context, SignedIn, bad_request, no_youtube_key
from viewflare.api.models import (
    AccountUpdate,
    ChannelUpdate,
    FeatureUpdate,
    NewChannel,
    SwitchUpdate,
    YouTubeLink,
)
from viewflare.channels import records
from viewflare.content import videos
from viewflare.core import features, limits
from viewflare.platforms import youtube
from viewflare.platforms.links import LinkError, parse_instagram, parse_tiktok, parse_youtube


def router(ctx: Context) -> APIRouter:
    api = APIRouter(prefix="/api")

    @api.get("/channels")
    def channels(user: SignedIn, include_archived: bool = False) -> list[dict]:
        """Channels with their accounts, oldest first. Archived ones only when asked for."""
        with ctx.db(user) as conn:
            return records.list_channels(conn, include_archived=include_archived)

    @api.patch("/channels/{channel_id}")
    def update_channel(user: SignedIn, channel_id: int, update: ChannelUpdate) -> dict:
        """Rename, archive or restore a channel. Its accounts and their history stay linked."""
        name = update.name.strip() if update.name is not None else None
        if update.name is not None:
            if not name:
                raise bad_request("name", "Give the channel a name.")
            if len(name) > 100:
                raise bad_request("name", "Keep the name under 100 characters.")
        alias = update.email_alias.strip() if update.email_alias is not None else None
        if alias and not records.is_email(alias):
            raise bad_request("email_alias", "This is not an email address.")
        with ctx.db(user) as conn:
            return records.update(conn, channel_id, name, alias, update.archived)

    @api.put("/channels/{channel_id}/switch", dependencies=[Depends(ctx.same_site_only)])
    def switch_channel(user: SignedIn, channel_id: int, update: SwitchUpdate) -> dict:
        """Turn a channel on or off. Its figures keep being recorded either way."""
        with ctx.db(user) as conn:
            return records.set_on(conn, channel_id, update.on)

    @api.get("/channels/{channel_id}/features")
    def get_channel_features(user: SignedIn, channel_id: int) -> dict[str, bool]:
        """Which features are on for a channel. A feature nobody switched is on."""
        with ctx.db(user) as conn:
            records.require(conn, channel_id)
            return features.enabled_for(conn, channel_id)

    @api.patch("/channels/{channel_id}/features")
    def update_channel_features(
        user: SignedIn, channel_id: int, update: FeatureUpdate
    ) -> dict[str, bool]:
        """Switch features on or off for a channel; returns the state of all of them."""
        unknown = sorted(set(update.features) - set(features.REGISTRY))
        if unknown:
            raise bad_request("features", f"Unknown feature: {unknown[0]}.")
        with ctx.db(user) as conn:
            return records.set_features(conn, channel_id, update.features)

    @api.patch("/accounts/{account_id}")
    def update_account(user: SignedIn, account_id: int, update: AccountUpdate) -> dict:
        """Move an account to another channel, or archive or restore it.

        The account row, found by its ID and keyed by (platform, platform_id), is never
        recreated, so every statistic recorded for it stays attached.
        """
        with ctx.db(user) as conn:
            return records.update_account(conn, account_id, update.channel_id, update.archived)

    def _fetch_youtube(user: CurrentUser, ref) -> youtube.YouTubeChannel:
        with ctx.db(user) as conn:
            ctx.need_network(conn, "youtube", "youtube_url")
            api_key = ctx.current(conn).youtube_api_key
            if not api_key:
                raise bad_request("youtube_url", no_youtube_key(user), status=400)
            limits.require_channel_slot(conn)
            if not limits.take_one(conn):
                raise limits.Reached(limits.OUT_OF_REQUESTS, limits.next_reset())
            videos.record_usage(conn, 1)
        try:
            found = youtube.fetch_channel(ref, api_key)
        except youtube.YouTubeError as exc:
            with ctx.db(user) as conn:
                if limits.hidden(conn, str(exc)):
                    raise limits.Reached(limits.OUT_OF_REQUESTS, limits.next_reset()) from exc
            raise bad_request("youtube_url", str(exc), status=502) from exc
        if found is None:
            raise bad_request("youtube_url", "No YouTube channel found at this link.")
        return found

    @api.post("/channels/{channel_id}/youtube", dependencies=[Depends(ctx.same_site_only)])
    def add_youtube(user: SignedIn, channel_id: int, link: YouTubeLink) -> dict:
        """Add a YouTube account to a channel that has none, from its link (public stats)."""
        try:
            ref = parse_youtube(link.youtube_url)
        except LinkError as exc:
            raise bad_request("youtube_url", str(exc)) from exc
        with ctx.db(user) as conn:
            records.require(conn, channel_id)
        found = _fetch_youtube(user, ref)
        with ctx.db(user) as conn:
            try:
                return records.add_youtube(conn, channel_id, found)
            except IntegrityError as exc:
                raise bad_request(
                    "youtube_url",
                    "This account was just added to another channel.",
                    status=409,
                ) from exc

    @api.post("/channels", status_code=201)
    def create_channel(user: SignedIn, new: NewChannel) -> dict:
        """Create a channel from its links. YouTube details are fetched from the YouTube API."""
        try:
            yt_ref = parse_youtube(new.youtube_url) if new.youtube_url else None
        except LinkError as exc:
            raise bad_request("youtube_url", str(exc)) from exc
        try:
            tiktok = parse_tiktok(new.tiktok_url).lower() if new.tiktok_url else None
        except LinkError as exc:
            raise bad_request("tiktok_url", str(exc)) from exc
        try:
            instagram = parse_instagram(new.instagram_url).lower() if new.instagram_url else None
        except LinkError as exc:
            raise bad_request("instagram_url", str(exc)) from exc

        if not (yt_ref or tiktok or instagram):
            raise bad_request(
                "youtube_url", "Paste at least one YouTube, TikTok or Instagram link."
            )
        if new.email_alias and not records.is_email(new.email_alias):
            raise bad_request("email_alias", "This is not an email address.")

        yt = _fetch_youtube(user, yt_ref) if yt_ref else None

        name = new.name or (yt.title if yt else None)
        if not name:
            raise bad_request("name", "Give the channel a name.")
        if len(name) > 100:
            raise bad_request("name", "Keep the name under 100 characters.")

        with ctx.db(user) as conn:
            try:
                return records.create(conn, name, new.email_alias, yt, tiktok, instagram)
            except IntegrityError as exc:
                # Another request linked the same account between our check and our insert.
                raise bad_request(
                    "youtube_url" if yt else "tiktok_url" if tiktok else "instagram_url",
                    "One of these accounts was just added to another channel.",
                    status=409,
                ) from exc

    return api
