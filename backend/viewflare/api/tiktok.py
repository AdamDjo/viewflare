"""The API routes of TikTok accounts."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import RedirectResponse

from viewflare.accounts.users import CurrentUser
from viewflare.api.deps import Context, SignedIn
from viewflare.channels import tiktok
from viewflare.core import switch
from viewflare.core.db import update_lock


def router(ctx: Context) -> APIRouter:
    # Connecting is `local_changes_only`: TikTok sends a desktop app's sign-in back to
    # localhost, so it can't work from another computer.
    settings = ctx.settings
    api = APIRouter(prefix="/api")

    @api.get("/tiktok", dependencies=[Depends(ctx.same_site_only)])
    def tiktok_status(user: SignedIn) -> dict:
        """Whether the app keys are set, the redirect URI to register, and each account."""
        with ctx.db(user) as conn:
            return {
                "configured": tiktok.configured(settings),
                "redirect_uri": settings.tiktok_redirect_uri if user.is_owner else "",
                "accounts": tiktok.states(conn),
            }

    def _begin(user: CurrentUser, channel_id: int | None) -> dict[str, str]:
        with ctx.db(user) as conn:
            try:
                return {"url": tiktok.begin_connect(conn, settings, channel_id)}
            except tiktok.ConnectError as exc:
                detail = {"field": None, "message": str(exc)}
                raise HTTPException(status_code=400, detail=detail) from exc

    @api.post("/tiktok/connect", dependencies=[Depends(ctx.local_changes_only)])
    def tiktok_connect_new(user: SignedIn) -> dict[str, str]:
        """Start TikTok sign-in to add a channel: returns the URL to open."""
        return _begin(user, None)

    @api.post(
        "/channels/{channel_id}/tiktok/connect", dependencies=[Depends(ctx.local_changes_only)]
    )
    def tiktok_connect(channel_id: int, user: SignedIn) -> dict[str, str]:
        """Start TikTok sign-in for a channel: returns the URL to open."""
        return _begin(user, channel_id)

    @api.get("/tiktok/callback", include_in_schema=False)
    def tiktok_callback(
        background: BackgroundTasks,
        user: SignedIn,
        state: str = "",
        code: str = "",
        error: str = "",
    ) -> RedirectResponse:
        """Where TikTok sends the browser back. Always ends on Settings with a fixed outcome
        word, so no text from the address ever reaches the page."""
        channel = ""
        with ctx.db(user) as conn:
            if error or not code or not state:
                if state:
                    tiktok.cancel_connect(conn, state)
                outcome = "denied"
            else:
                try:
                    outcome, channel_id, account_id = tiktok.finish_connect(
                        conn, settings, state, code
                    )
                    channel = f"&channel={channel_id}"
                    background.add_task(_first_sync, user, account_id)
                except tiktok.ConnectError as exc:
                    outcome = exc.code
        return RedirectResponse(f"/#/settings?tiktok={outcome}{channel}", status_code=303)

    def _first_sync(user: CurrentUser, account_id: int) -> None:
        with ctx.db(user) as conn, update_lock(conn, wait=60) as taken:
            if taken:  # else the worker reads it: a new account is due at once
                tiktok.sync_all(conn, settings, account_id)  # errors are kept on the account

    @api.delete("/accounts/{account_id}/tiktok", dependencies=[Depends(ctx.same_site_only)])
    def tiktok_disconnect(user: SignedIn, account_id: int) -> dict[str, bool]:
        """Forget a TikTok sign-in. The videos and their history stay."""
        with ctx.db(user) as conn:
            if not switch.network_on(conn, "tiktok"):  # disconnecting tells TikTok
                detail = {"field": None, "message": "TikTok is turned off in Settings."}
                raise HTTPException(status_code=409, detail=detail)
            tiktok.disconnect(conn, settings, account_id)
            return {"connected": False}

    return api
