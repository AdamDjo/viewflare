"""Instagram accounts, connected with a token of the user's Meta app."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends

from viewflare.api.deps import Context, bad_request
from viewflare.api.models import InstagramToken
from viewflare.channels import instagram, records
from viewflare.core.db import open_db


def router(ctx: Context) -> APIRouter:
    api = APIRouter(prefix="/api")

    @api.post("/channels/instagram", dependencies=[Depends(ctx.local_changes_only)])
    def instagram_create(body: InstagramToken, background: BackgroundTasks) -> dict:
        """Create a channel from a token of the user's Meta app, connected in one go."""
        return _connect_instagram(None, body, background)

    @api.post("/channels/{channel_id}/instagram", dependencies=[Depends(ctx.local_changes_only)])
    def instagram_connect(
        channel_id: int, body: InstagramToken, background: BackgroundTasks
    ) -> dict:
        """Connect a channel's Instagram account with a token from the user's Meta app."""
        return _connect_instagram(channel_id, body, background)

    def _connect_instagram(
        channel_id: int | None, body: InstagramToken, background: BackgroundTasks
    ) -> dict:
        with open_db(ctx.settings.database_url) as conn:
            if channel_id is not None:
                records.require(conn, channel_id)
            try:
                channel_id, account_ids = instagram.connect(
                    conn, ctx.current(conn), channel_id, body.token, body.user_id
                )
            except instagram.SeveralAccounts as several:
                return {"connected": False, "choose": several.accounts}
            except instagram.ConnectError as exc:
                raise bad_request("token", str(exc)) from exc
            channel = records.list_channels(conn, channel_id)
        for account_id in account_ids:
            background.add_task(_first_instagram_sync, account_id)
        return {"connected": True, "channel": channel[0] if channel else None}

    def _first_instagram_sync(account_id: int) -> None:
        with open_db(ctx.settings.database_url) as conn:
            instagram.sync_all(conn, ctx.current(conn), account_id)  # errors are kept per account

    @api.delete("/accounts/{account_id}/instagram", dependencies=[Depends(ctx.same_site_only)])
    def instagram_disconnect(account_id: int) -> dict[str, bool]:
        """Forget an Instagram token. The posts and their history stay."""
        with open_db(ctx.settings.database_url) as conn:
            instagram.disconnect(conn, account_id)
            return {"connected": False}

    return api
