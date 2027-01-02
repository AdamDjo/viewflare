"""Who may come in once Google has said who they are.

An account is found by Google's subject ID only, never by email address. A new one needs an
invitation, except for the owner: everything below happens in one transaction.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi_users import exceptions
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError

from viewflare.accounts.models import Session, User
from viewflare.accounts.sessions import LIFETIME_SECONDS, Sessions
from viewflare.core.config import Settings

PROVIDER = "google"


class Refused(Exception):
    """This person does not come in; `code` tells the sign-in screen why."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def sign_in(
    sessions: Sessions,
    settings: Settings,
    *,
    subject: str,
    email: str,
    email_verified: bool,
    name: str | None,
    invitation_hash: str | None,
    previous_token: str | None,
) -> str:
    """Find or create the account and open a new session; returns its token."""
    if not email or email_verified is not True:
        raise Refused("unverified")
    identity = {
        "oauth_name": PROVIDER,
        "account_id": subject,
        "account_email": email,
        "access_token": "",  # Google's tokens are not kept
    }

    async def work() -> str:
        async with sessions.database() as session:
            manager = sessions.manager(session)
            try:
                user = await manager.get_by_oauth_account(PROVIDER, subject)
            except exceptions.UserNotExists:
                user = await _new_account(session, manager)
            if not user.is_active:
                # Removed by the owner: only a new invitation opens the account again.
                if user.is_superuser or not invitation_hash:
                    raise Refused("refused")
                await _use_invitation(session)
                # The row may have been erased since it was read: then nothing comes back.
                opened = await session.execute(
                    text(
                        "UPDATE users SET is_active = true, removed_at = NULL "
                        "WHERE id = :id RETURNING id"
                    ),
                    {"id": user.id},
                )
                if opened.scalar_one_or_none() is None:
                    raise Refused("refused")
                await session.refresh(user, ["is_active"])
            if name:
                user.name = name
            strategy = sessions.strategy(session)
            if previous_token:
                await strategy.destroy_token(previous_token)
            expired = datetime.now(UTC) - timedelta(seconds=LIFETIME_SECONDS)
            await session.execute(delete(Session).where(Session.created_at < expired))
            return await strategy.write_token(user)

    async def _use_invitation(session) -> int:
        if not invitation_hash:
            raise Refused("invitation_needed")
        # The row stays locked until the account exists: a second use waits, then finds it used.
        used = await session.execute(
            text(
                "UPDATE invitations SET used_at = now() WHERE token_hash = :hash "
                "AND used_at IS NULL AND revoked_at IS NULL AND expires_at > now() RETURNING id"
            ),
            {"hash": invitation_hash},
        )
        invitation_id = used.scalar_one_or_none()
        if invitation_id is None:
            raise Refused("invitation_invalid")
        return invitation_id

    async def _new_account(session, manager) -> User:
        if email.casefold() == settings.owner_email:
            query = select(User).where(User.is_superuser).with_for_update(of=User)
            found = await session.execute(query)
            owner = found.unique().scalar_one_or_none()
            if owner is None:
                owner = await manager.user_db.create(
                    {"email": email, "hashed_password": "!", "is_superuser": True}
                )
            if not owner.oauth_accounts:  # the owner of the local mode, or a new one
                owner.email, owner.is_verified = email, True
                await session.flush()
                return await manager.user_db.add_oauth_account(owner, identity)
        invitation_id = await _use_invitation(session)
        try:
            user = await manager.oauth_callback(
                PROVIDER,
                "",
                subject,
                email,
                associate_by_email=False,
                is_verified_by_default=True,
            )
        except exceptions.UserAlreadyExists:
            raise Refused("refused") from None
        await session.execute(
            text("UPDATE invitations SET used_by = :user WHERE id = :id"),
            {"user": user.id, "id": invitation_id},
        )
        return user

    try:
        return sessions.run(work)
    except IntegrityError:  # two sign-ins at once, or an address another account holds
        raise Refused("refused") from None
