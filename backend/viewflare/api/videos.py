"""The Videos table, one video's reach, the release calendar and the manual refresh."""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import AwareDatetime

from viewflare.analytics import channel_analytics, money, studio, traffic
from viewflare.api.deps import Context, bad_request
from viewflare.content import releases, schedule, video_list, videos
from viewflare.content.video_list import VideoQuery
from viewflare.core import switch
from viewflare.core.db import open_db
from viewflare.inbox import comments
from viewflare.jobs import scheduler


def router(ctx: Context) -> APIRouter:
    api = APIRouter(prefix="/api")

    @api.get("/videos")
    def list_videos(query: Annotated[VideoQuery, Query()]) -> dict:
        """One page of videos of every active YouTube account, filtered and sorted.

        Reads the database only: it never spends API quota.
        """
        with open_db(ctx.settings.database_url) as conn:
            return video_list.list_videos(
                conn, query, scheduler.auto_refresh_status(conn, ctx.settings)
            )

    @api.get("/videos/{video_id}/reach")
    def video_reach(video_id: int) -> dict:
        """Thumbnail impressions and click-through rate of one video, by traffic source.

        Reads the database only: it never calls Google.
        """
        with open_db(ctx.settings.database_url) as conn:
            return traffic.reach_by_source(conn, video_id=video_id)

    @api.get("/calendar")
    def calendar(
        start: AwareDatetime,
        end: AwareDatetime,
        channel_id: int | None = None,
        network: Literal["youtube", "instagram", "tiktok"] | None = None,
    ) -> dict:
        """Published and scheduled releases from `start` up to `end`, at most two months.

        Reads the database only: it never spends API quota.
        """
        if not timedelta(0) < end - start <= timedelta(days=62):
            raise bad_request("end", "Ask for two months at most.")
        with open_db(ctx.settings.database_url) as conn:
            return releases.build(conn, start, end, channel_id, network)

    @api.post("/videos/refresh")
    def refresh_videos() -> dict:
        """Fetch every video's public stats from YouTube now, then list the newest."""
        with open_db(ctx.settings.database_url) as conn:
            if switch.network_on(conn, "youtube"):
                api_key = ctx.current(conn).youtube_api_key
                if not api_key:
                    raise bad_request(
                        None, "Add your YouTube key in Settings, under Connections.", status=400
                    )
                try:
                    videos.refresh_youtube_videos(conn, api_key)
                except videos.RefreshRunning as exc:
                    raise bad_request(None, str(exc), status=409) from exc
                schedule.sync_all(conn, ctx.current(conn))  # errors are kept per account
                studio.sync_all(conn, ctx.current(conn), force=True)  # errors: see the connection
                traffic.sync_all(conn, ctx.current(conn), force=True)  # errors are kept per account
                channel_analytics.sync_all(conn, ctx.current(conn), force=True)  # same
                money.sync_all(conn, ctx.current(conn), force=True)  # same
                comments.sync_all(conn, api_key)  # errors are kept on the account
            return video_list.list_videos(
                conn, VideoQuery(), scheduler.auto_refresh_status(conn, ctx.settings)
            )

    return api
