"""My account: what a person can do with their own data."""

from __future__ import annotations

from collections.abc import Iterator
from typing import IO

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from viewflare.accounts import erasure, export, users
from viewflare.accounts.sessions import Sessions
from viewflare.api.auth import need_accounts
from viewflare.api.deps import Context, SignedIn, bad_request
from viewflare.core import erasures

CONFIRMATION = "delete"


class News(BaseModel):
    on: bool


class Deletion(BaseModel):
    confirm: str = Field(max_length=20)


def _chunks(file: IO[bytes]) -> Iterator[bytes]:
    with file:
        while chunk := file.read(64 * 1024):
            yield chunk


def router(ctx: Context, sessions: Sessions) -> APIRouter:
    settings = ctx.settings
    api = APIRouter(prefix="/api")
    ACCOUNTS = Depends(need_accounts)  # noqa: N806
    CHANGE = Depends(ctx.same_site_only)  # noqa: N806

    @api.get("/account", dependencies=[CHANGE])
    def account(user: SignedIn) -> dict:
        """The news choice (accounts mode only), and for the owner what was erased."""
        with ctx.db(user) as conn:
            return {
                "news": users.account(conn) if settings.accounts else None,
                "erasures": erasures.recent(conn) if user.is_owner else [],
            }

    @api.put("/account/news", dependencies=[ACCOUNTS, CHANGE])
    def news(user: SignedIn, body: News) -> dict:
        with ctx.db(user) as conn:
            users.choose_news(conn, body.on)
            return users.account(conn)

    @api.post("/account/export", dependencies=[CHANGE])
    def export_data(user: SignedIn) -> Response:
        with ctx.db(user) as conn:
            if not export.claim(conn):
                raise bad_request(None, "Wait a minute before asking again.", status=429)
            file, name, media_type = export.build(conn)
        headers = {
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
        }
        return StreamingResponse(_chunks(file), media_type=media_type, headers=headers)

    @api.post("/account/sign-out-everywhere", dependencies=[ACCOUNTS, CHANGE])
    def sign_out_everywhere(user: SignedIn) -> Response:
        """End every session, this one included."""
        sessions.end_all(user.id)
        return sessions.logout_response()

    @api.post("/account/delete", dependencies=[CHANGE])
    def delete(user: SignedIn, body: Deletion, request: Request) -> Response:
        if body.confirm.strip().lower() != CONFIRMATION:
            raise bad_request("confirm", f'Type "{CONFIRMATION}" to confirm.')
        with ctx.db(user) as conn:
            erasure.erase_account(conn, settings)
        # Local mode remembers who the owner is: read it again.
        request.app.state.local_owner = None
        if settings.accounts:
            return sessions.logout_response()
        return JSONResponse({"deleted": True})

    return api
