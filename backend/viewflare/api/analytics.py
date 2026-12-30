"""The figures of the Overview, Growth and video pages, read from the database only."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query

from viewflare.analytics import (
    growth,
    insights,
    networks,
    overview,
    retention,
    search_terms,
    traffic,
)
from viewflare.api.deps import Context
from viewflare.content import changes
from viewflare.core.db import open_db
from viewflare.jobs import scheduler


def router(ctx: Context) -> APIRouter:
    api = APIRouter(prefix="/api")

    @api.get("/filter-channels")
    def filter_channels() -> list[dict]:
        """The channels of the shared filter. Reads the database only."""
        with open_db(ctx.settings.database_url) as conn:
            now = int(datetime.now(UTC).timestamp())
            status = scheduler.auto_refresh_status(conn, ctx.settings)
            menu = overview.channel_menu(conn, status, now)
            found = networks.available(conn)
            return [channel | {"networks": found.get(channel["id"], [])} for channel in menu]

    @api.get("/overview")
    def get_overview(
        channel_id: int | None = None, period: Literal["7", "28", "90"] = "28"
    ) -> dict:
        """What the Overview page shows, computed from the stored videos and their history.

        Reads the database only: it never spends API quota.
        """
        with open_db(ctx.settings.database_url) as conn:
            now = int(datetime.now(UTC).timestamp())
            status = scheduler.auto_refresh_status(conn, ctx.settings)
            data = overview.build(conn, status, now, channel_id, int(period))
            found = networks.summaries(conn, now, int(period))
            for card in data["channels"]:
                card["networks"] = found.get(card["id"], [])
            return data

    @api.get("/growth")
    def get_growth(channel_id: int | None = None, period: Literal["7", "28", "90"] = "28") -> dict:
        """Where each channel loses people, against its own past, and what to do next.

        Reads the database only: it never calls Google.
        """
        return ctx.youtube_figures(lambda conn: growth.build(conn, int(period), channel_id))

    @api.get("/insights")
    def get_insights() -> dict:
        """Channel and video diagnoses from stored metrics, without calling any platform."""
        now = int(datetime.now(UTC).timestamp())
        return ctx.youtube_figures(lambda conn: insights.build(conn, now))

    @api.get("/retention")
    def list_retention(
        video_id: Annotated[list[int], Query(max_length=200)] = [],  # noqa: B006
    ) -> dict:
        """The retention curves of the given videos, with their channels' state.

        Reads the database only: it never calls Google.
        """
        return ctx.youtube_figures(lambda conn: retention.list_curves(conn, video_id))

    @api.get("/search-terms")
    def list_search_terms() -> dict:
        """The YouTube searches that bring viewers, per channel and per video.

        Reads the database only: it never calls Google.
        """
        return ctx.youtube_figures(search_terms.list_by_channel)

    @api.get("/changes")
    def list_changes(video_id: int | None = None) -> dict:
        """The latest title and thumbnail changes of every channel, with the click-through
        rate before and after each.

        Reads the database only: it never spends API quota.
        """
        return ctx.youtube_figures(lambda conn: changes.list_by_channel(conn, video_id))

    @api.get("/traffic")
    def list_traffic() -> dict:
        """Where views come from, per channel and per video.

        Reads the database only: it never calls Google.
        """
        return ctx.youtube_figures(traffic.list_by_channel)

    return api
