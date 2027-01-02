"""Comments and emails waiting for an answer."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from viewflare.api.deps import Context
from viewflare.core.db import open_db
from viewflare.inbox import comments, emails


def router(ctx: Context) -> APIRouter:
    api = APIRouter(prefix="/api")
    mail = emails.Reader()

    @api.get("/comments")
    def list_comments(video_id: int | None = None) -> dict:
        """The comments to answer of every active channel, questions first.

        Reads the database only: it never spends API quota.
        """
        with open_db(ctx.settings.database_url) as conn:
            return {"channels": comments.list_by_channel(conn, video_id)}

    @api.get("/emails", dependencies=[Depends(ctx.same_site_only)])
    def list_emails() -> dict:
        """Sender, subject and date of the unread emails of every channel, read from the
        mailbox (read-only) and never stored."""
        with open_db(ctx.settings.database_url) as conn:
            return emails.inbox(conn, ctx.current(conn), mail)

    @api.get("/inbox-counts")
    def inbox_counts() -> dict[str, int | None]:
        """What waits for an answer, from the database only. None: not known."""
        with open_db(ctx.settings.database_url) as conn:
            return {
                "comments": comments.waiting(conn),
                "emails": emails.stored_unread(conn, ctx.current(conn)),
            }

    return api
