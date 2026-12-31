"""The Videos table, one video's reach, the release calendar and the manual refresh."""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import AwareDatetime

from viewflare.analytics import channel_analytics, money, studio, traffic
from viewflare.api.deps import Context, SignedIn, bad_request, no_youtube_key
from viewflare.content import releases, schedule, video_list, videos
from viewflare.content.video_list import VideoQuery
from viewflare.core import limits, switch
from viewflare.core.db import update_lock
from viewflare.inbox import comments
from viewflare.jobs import scheduler

# The Refresh button reads again the public figures older than this.
JUST_READ = timedelta(minutes=5)


def router(ctx: Context) -> APIRouter:
    api = APIRouter(prefix="/api")

    @api.get("/videos")
    def list_videos(user: SignedIn, query: Annotated[VideoQuery, Query()]) -> dict:
        """One page of videos of every active YouTube account, filtered and sorted.

        Reads the database only: it never spends API quota.
        """
        with ctx.db(user) as conn:
            return video_list.list_videos(
                conn, query, scheduler.auto_refresh_status(conn, ctx.settings)
            )

    @api.get("/videos/{video_id}/reach")
    def video_reach(user: SignedIn, video_id: int) -> dict:
        """Thumbnail impressions and click-through rate of one video, by traffic source.

        Reads the database only: it never calls Google.
        """
        with ctx.db(user) as conn:
            return traffic.reach_by_source(conn, video_id=video_id)

    @api.get("/calendar")
    def calendar(
        user: SignedIn,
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
        with ctx.db(user) as conn:
            return releases.build(conn, start, end, channel_id, network)

    @api.post("/videos/refresh")
    def refresh_videos(user: SignedIn) -> dict:
        """Fetch every video's public stats from YouTube now, then list the newest."""
        # A moment's wait: the worker takes the same lock to see what is due.
        with ctx.db(user) as conn, update_lock(conn, wait=2) as taken:
            if switch.network_on(conn, "youtube"):
                if not taken:
                    raise bad_request(
                        None, "Videos are already refreshing. Wait for it to finish.", status=409
                    )
                api_key = ctx.current(conn).youtube_api_key
                if not api_key:
                    raise bad_request(None, no_youtube_key(user), status=400)
                limits.claim_refresh(conn)
                reader = videos.reader(conn, api_key)
                videos.refresh_youtube_videos(conn, api_key, shared=reader, max_age=JUST_READ)
                schedule.sync_all(conn, ctx.current(conn))  # errors are kept per account
                studio.sync_all(conn, ctx.current(conn), force=True)  # errors: see the connection
                traffic.sync_all(conn, ctx.current(conn), force=True)  # errors are kept per account
                channel_analytics.sync_all(conn, ctx.current(conn), force=True)  # same
                money.sync_all(conn, ctx.current(conn), force=True)  # same
                comments.sync_all(conn, api_key, shared=reader)  # errors: on the account
            return video_list.list_videos(
                conn, VideoQuery(), scheduler.auto_refresh_status(conn, ctx.settings)
            )

    return api
