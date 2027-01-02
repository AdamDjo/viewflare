"""The automatic updates, as the owner of the server sees them."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from viewflare.api.deps import Context, server_owner
from viewflare.core.db import SYSTEM, open_db, snapshot
from viewflare.jobs import state


def router(ctx: Context) -> APIRouter:
    api = APIRouter(prefix="/api")

    @api.get("/updates", dependencies=[Depends(server_owner)])
    def updates() -> dict:
        """Whether the worker is running, how the last round went, and what waits.

        No figure and no channel: a problem names the person and the network only.
        """
        # For no user, to see every turn: nothing else of anybody's is readable so.
        with open_db(ctx.settings.database_url, SYSTEM) as conn, snapshot(conn):
            # Without accounts there is nobody to share the quota with.
            usage = state.usage(conn) if ctx.settings.accounts else None
            return {"auto_refresh": ctx.settings.auto_refresh, "usage": usage} | state.status(conn)

    return api
