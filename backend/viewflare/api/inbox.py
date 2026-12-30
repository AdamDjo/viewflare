"""Comments and emails waiting for an answer."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from viewflare.api.deps import Context, SignedIn
from viewflare.inbox import comments, emails


def router(ctx: Context) -> APIRouter:
    api = APIRouter(prefix="/api")
    mail = emails.Reader()  # the mailbox is the owner's alone

    @api.get("/comments")
    def list_comments(user: SignedIn, video_id: int | None = None) -> dict:
        """The comments to answer of every active channel, questions first.

        Reads the database only: it never spends API quota.
        """
        with ctx.db(user) as conn:
            return {"channels": comments.list_by_channel(conn, video_id)}

    @api.get("/emails", dependencies=[Depends(ctx.same_site_only)])
    def list_emails(user: SignedIn) -> dict:
        """Sender, subject and date of the unread emails of every channel, read from the
        mailbox (read-only) and never stored."""
        if not user.is_owner:  # for anyone else there is no mailbox
            raise HTTPException(status_code=404, detail="No API endpoint at /api/emails")
        with ctx.db(user) as conn:
            return emails.inbox(conn, ctx.current(conn), mail)

    @api.get("/inbox-counts")
    def inbox_counts(user: SignedIn) -> dict[str, int | None]:
        """What waits for an answer, from the database only. None: not known."""
        with ctx.db(user) as conn:
            return {
                "comments": comments.waiting(conn),
                "emails": emails.stored_unread(conn, ctx.current(conn)) if user.is_owner else None,
            }

    return api
