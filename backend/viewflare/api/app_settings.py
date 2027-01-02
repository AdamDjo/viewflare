"""Settings of the whole app: the features offered and the networks in use."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends

from viewflare.api.deps import Context, bad_request
from viewflare.api.models import NetworkUpdate
from viewflare.core import features, switch
from viewflare.core.db import open_db


def router(ctx: Context) -> APIRouter:
    api = APIRouter(prefix="/api")

    @api.get("/features")
    def list_features() -> list[dict]:
        """Every optional feature a channel can switch on or off, of the networks in use."""
        with open_db(ctx.settings.database_url) as conn:
            youtube_on = switch.network_on(conn, "youtube")
        return [
            {"key": f.key, "label": f.label, "description": f.description}
            for f in features.REGISTRY.values()
            if youtube_on or f.key in features.ANY_NETWORK
        ]

    @api.get("/networks")
    def list_networks() -> list[dict]:
        """The networks Settings can turn on or off, and which are on."""
        with open_db(ctx.settings.database_url) as conn:
            return switch.network_states(conn)

    @api.put("/networks/{network}", dependencies=[Depends(ctx.same_site_only)])
    def switch_network(
        network: Literal["youtube", "instagram", "tiktok"], update: NetworkUpdate
    ) -> list[dict]:
        """Turn a network on or off for the whole app. Nothing is deleted."""
        with open_db(ctx.settings.database_url) as conn:
            if not switch.set_network(conn, network, update.on):
                raise bad_request(None, "Keep at least one network on.", status=409)
            return switch.network_states(conn)

    return api
