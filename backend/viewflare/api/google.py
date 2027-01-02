"""Google sign-in: connect a YouTube account, ask for revenue access, disconnect."""

from __future__ import annotations

import contextlib

from fastapi import APIRouter, Depends
from fastapi.responses import RedirectResponse

from viewflare.analytics import money, studio
from viewflare.api.deps import Context, SignedIn, bad_request
from viewflare.channels import records
from viewflare.content import schedule
from viewflare.core import limits, switch
from viewflare.core.db import update_lock


def router(ctx: Context) -> APIRouter:
    api = APIRouter(prefix="/api")

    @api.post("/channels/{channel_id}/google/connect", dependencies=[Depends(ctx.same_site_only)])
    def google_connect(channel_id: int, user: SignedIn) -> dict[str, str]:
        """Start Google sign-in for a channel's YouTube account: returns the URL to open."""
        with ctx.db(user) as conn:
            records.require(conn, channel_id)
            ctx.need_network(conn, "youtube")
            if studio.youtube_account(conn, channel_id) is None:
                limits.require_channel_slot(conn)  # before Google's screen, not after it
            try:
                return {"url": studio.begin_connect(conn, ctx.current(conn), channel_id)}
            except studio.StudioError as exc:
                raise bad_request(None, str(exc), status=400) from exc

    @api.post("/google/connect", dependencies=[Depends(ctx.same_site_only)])
    def google_connect_new(user: SignedIn) -> dict[str, str]:
        """Start Google sign-in to add a channel: Google's user picks which one."""
        with ctx.db(user) as conn:
            ctx.need_network(conn, "youtube")
            limits.require_channel_slot(conn)
            try:
                return {"url": studio.begin_connect_new(conn, ctx.current(conn))}
            except studio.StudioError as exc:
                raise bad_request(None, str(exc), status=400) from exc

    @api.delete("/channels/{channel_id}/google", dependencies=[Depends(ctx.same_site_only)])
    def google_disconnect(user: SignedIn, channel_id: int) -> dict[str, bool]:
        """Forget a channel's Google connection and the Studio figures it fetched."""
        with ctx.db(user) as conn:
            ctx.need_network(conn, "youtube")  # disconnecting tells Google
            studio.disconnect(conn, ctx.settings, channel_id)
            return {"connected": False}

    @api.post("/channels/{channel_id}/revenue/connect", dependencies=[Depends(ctx.same_site_only)])
    def revenue_connect(channel_id: int, user: SignedIn) -> dict[str, str]:
        """Ask Google for read-only revenue access on top of a channel's connection."""
        with ctx.db(user) as conn:
            ctx.need_network(conn, "youtube")
            try:
                return {"url": studio.begin_revenue(conn, ctx.current(conn), channel_id)}
            except studio.StudioError as exc:
                raise bad_request(None, str(exc), status=400) from exc

    @api.get("/google/callback", include_in_schema=False)
    def google_callback(
        user: SignedIn,
        state: str = "",
        code: str = "",
        error: str = "",
    ) -> RedirectResponse:
        """Where Google sends the browser back. Always ends on Settings with a fixed outcome
        word, so no text from the address ever reaches the page."""
        added_to = None
        with ctx.db(user) as conn:
            revenue = studio.revenue_state(conn, state)
            # YouTube turned off since the sign-in started: drop it, without calling Google.
            if error or not code or not state or not switch.network_on(conn, "youtube"):
                # Drop the state if we know it, so an abandoned sign-in leaves nothing.
                if state:
                    studio.drop_state(conn, state)
                # Google answers access_denied both when the user says no and when the project
                # is still in Testing: say so, as the second is the common one at setup.
                outcome = "blocked" if error == "access_denied" else "denied"
            else:
                try:
                    outcome, added_to = studio.finish_connect(conn, ctx.current(conn), state, code)
                    # Connected all the same if this fails; the next refresh retries.
                    with contextlib.suppress(Exception), update_lock(conn, wait=2) as taken:
                        if not taken:
                            pass  # an update is running: the next one reads this connection
                        elif revenue is None:
                            studio.sync_all(conn, ctx.current(conn), force=True)
                            schedule.sync_all(conn, ctx.current(conn))
                        else:
                            money.sync_all(
                                conn, ctx.current(conn), force=True, account_id=revenue["id"]
                            )
                except studio.StudioError as exc:
                    outcome = exc.code
        if revenue is not None:  # back to where it was asked from
            return RedirectResponse(
                f"/#/channels/{revenue['channel_id']}?tab=money&revenue={outcome}",
                status_code=303,
            )
        # The page goes on with the channel just added, or given its YouTube account.
        channel = f"&channel={added_to}" if outcome in ("added", "linked") else ""
        return RedirectResponse(f"/#/settings?google={outcome}{channel}", status_code=303)

    return api
