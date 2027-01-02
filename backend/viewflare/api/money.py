"""Revenue, typed RPM ranges and Partner Program progress."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends

from viewflare.analytics import money
from viewflare.api.deps import Context, bad_request
from viewflare.api.models import RpmUpdate
from viewflare.channels import records
from viewflare.core.db import open_db


def router(ctx: Context) -> APIRouter:
    api = APIRouter(prefix="/api")

    @api.get("/channels/{channel_id}/rpm")
    def get_rpm(channel_id: int) -> dict:
        with open_db(ctx.settings.database_url) as conn:
            records.require(conn, channel_id)
            return money.typed_rpm(conn, channel_id)

    @api.put("/channels/{channel_id}/rpm", dependencies=[Depends(ctx.same_site_only)])
    def put_rpm(channel_id: int, update: RpmUpdate) -> dict:
        with open_db(ctx.settings.database_url) as conn:
            records.require(conn, channel_id)
            ranges = {
                kind: (value.low, value.high)
                for kind, value in (("video", update.video), ("short", update.short))
            }
            try:
                money.set_rpm(conn, channel_id, update.currency, ranges)
            except money.RpmError as exc:
                raise bad_request(exc.field, str(exc)) from exc
            return money.typed_rpm(conn, channel_id)

    @api.get("/money")
    def get_money(channel_id: int | None = None, period: Literal["7", "28", "90"] = "28") -> dict:
        """Real or estimated revenue and Partner Program progress. Reads the database only."""
        return ctx.youtube_figures(lambda conn: money.build(conn, int(period), channel_id))

    return api
