"""The API routes of TikTok accounts."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse

from viewflare import switch, tiktok
from viewflare.config import Settings
from viewflare.db import open_db

Guard = Callable[[Request], None]


def tiktok_router(settings: Settings, local_only: Guard, same_site: Guard) -> APIRouter:
    """`local_only` guards what only the computer running ViewFlare may do: TikTok sends a
    desktop app's sign-in back to localhost, so it can't work from another computer."""
    router = APIRouter(prefix="/api")

    @router.get("/tiktok", dependencies=[Depends(same_site)])
    def tiktok_status() -> dict:
        """Whether the app keys are set, the redirect URI to register, and each account."""
        with open_db(settings.db_path) as conn:
            return {
                "configured": tiktok.configured(settings),
                "redirect_uri": settings.tiktok_redirect_uri,
                "accounts": tiktok.states(conn),
            }

    def _begin(channel_id: int | None) -> dict[str, str]:
        with open_db(settings.db_path) as conn:
            try:
                return {"url": tiktok.begin_connect(conn, settings, channel_id)}
            except tiktok.ConnectError as exc:
                detail = {"field": None, "message": str(exc)}
                raise HTTPException(status_code=400, detail=detail) from exc

    @router.post("/tiktok/connect", dependencies=[Depends(local_only)])
    def tiktok_connect_new() -> dict[str, str]:
        """Start TikTok sign-in to add a channel: returns the URL to open."""
        return _begin(None)

    @router.post("/channels/{channel_id}/tiktok/connect", dependencies=[Depends(local_only)])
    def tiktok_connect(channel_id: int) -> dict[str, str]:
        """Start TikTok sign-in for a channel: returns the URL to open."""
        return _begin(channel_id)

    @router.get("/tiktok/callback", include_in_schema=False)
    def tiktok_callback(
        background: BackgroundTasks, state: str = "", code: str = "", error: str = ""
    ) -> RedirectResponse:
        """Where TikTok sends the browser back. Always ends on Settings with a fixed outcome
        word, so no text from the address ever reaches the page."""
        channel = ""
        with open_db(settings.db_path) as conn:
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
                    background.add_task(_first_sync, account_id)
                except tiktok.ConnectError as exc:
                    outcome = exc.code
        return RedirectResponse(f"/#/settings?tiktok={outcome}{channel}", status_code=303)

    def _first_sync(account_id: int) -> None:
        with open_db(settings.db_path) as conn:
            tiktok.sync_all(conn, settings, account_id)  # errors are kept on the account

    @router.delete("/accounts/{account_id}/tiktok", dependencies=[Depends(same_site)])
    def tiktok_disconnect(account_id: int) -> dict[str, bool]:
        """Forget a TikTok sign-in. The videos and their history stay."""
        with open_db(settings.db_path) as conn:
            if not switch.network_on(conn, "tiktok"):  # disconnecting tells TikTok
                detail = {"field": None, "message": "TikTok is turned off in Settings."}
                raise HTTPException(status_code=409, detail=detail)
            tiktok.disconnect(conn, settings, account_id)
            return {"connected": False}

    return router
