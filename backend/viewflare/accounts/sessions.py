"""Sessions, and everything else done through FastAPI Users.

It reads the database through SQLAlchemy, on the same psycopg driver as the rest of the app.
Each call runs on its own event loop and connection: the routes stay plain functions, and the
loop is the one psycopg needs on Windows too.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

import psycopg
from fastapi import Response
from fastapi_users import BaseUserManager, IntegerIDMixin
from fastapi_users.authentication import AuthenticationBackend, CookieTransport
from fastapi_users.authentication.strategy.db import DatabaseStrategy
from fastapi_users_db_sqlalchemy import SQLAlchemyUserDatabase
from fastapi_users_db_sqlalchemy.access_token import SQLAlchemyAccessTokenDatabase
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from viewflare.accounts.models import OAuthAccount, Session, User
from viewflare.accounts.tokens import digest
from viewflare.accounts.users import CurrentUser
from viewflare.core.config import Settings

LIFETIME_SECONDS = 14 * 24 * 60 * 60


class UserManager(IntegerIDMixin, BaseUserManager[User, int]):
    pass


class HashedStrategy(DatabaseStrategy[User, int, Session]):
    """FastAPI Users' database sessions, storing only the hash of each token."""

    async def read_token(self, token, user_manager):
        return await super().read_token(token and digest(token), user_manager)

    async def write_token(self, user: User) -> str:
        values = self._create_access_token_dict(user)
        token = values["token"]
        await self.database.create({**values, "token": digest(token)})
        return token

    async def destroy_token(self, token: str, user: User | None = None) -> None:
        await super().destroy_token(digest(token), user)


class Sessions:
    """The session cookie and the database behind it."""

    def __init__(self, settings: Settings) -> None:
        self.database_url = settings.database_url
        secure = settings.address.startswith("https://")
        self.cookie = ("__Host-" if secure else "") + "viewflare_session"
        self.backend = AuthenticationBackend(
            name="cookie",
            transport=CookieTransport(
                cookie_name=self.cookie,
                cookie_max_age=LIFETIME_SECONDS,
                cookie_secure=secure,
                cookie_httponly=True,
                cookie_samesite="lax",
            ),
            get_strategy=lambda: None,
        )

    @asynccontextmanager
    async def database(self):
        """A SQLAlchemy session in one transaction: all of it is kept, or none."""
        engine = create_async_engine(
            "postgresql+psycopg://",
            async_creator=lambda: psycopg.AsyncConnection.connect(
                self.database_url, connect_timeout=5, options="-c TimeZone=UTC -c DateStyle=ISO"
            ),
            poolclass=NullPool,
        )
        try:
            async with (
                engine.connect() as connection,
                connection.begin(),
                # What FastAPI Users commits is a savepoint of this transaction.
                AsyncSession(
                    bind=connection,
                    join_transaction_mode="create_savepoint",
                    expire_on_commit=False,
                ) as session,
            ):
                yield session
                await session.commit()  # not reached when the block raises
        finally:
            await engine.dispose()

    def run(self, work: Callable[[], Awaitable[Any]]) -> Any:
        """Run async work from a plain function."""
        return asyncio.run(work(), loop_factory=asyncio.SelectorEventLoop)

    @staticmethod
    def manager(session: AsyncSession) -> UserManager:
        return UserManager(SQLAlchemyUserDatabase(session, User, OAuthAccount))

    @staticmethod
    def strategy(session: AsyncSession) -> HashedStrategy:
        return HashedStrategy(SQLAlchemyAccessTokenDatabase(session, Session), LIFETIME_SECONDS)

    def user(self, token: str) -> CurrentUser | None:
        """Who holds this session cookie; None when it is unknown, ended or expired."""
        if not token or len(token) > 100:
            return None

        async def work():
            async with self.database() as session:
                user = await self.strategy(session).read_token(token, self.manager(session))
                if user is None or not user.is_active:
                    return None
                return CurrentUser(user.id, user.email, user.name, user.is_superuser)

        return self.run(work)

    def login_response(self, token: str) -> Response:
        return self.run(lambda: self.backend.transport.get_login_response(token))

    def logout_response(self) -> Response:
        return self.run(self.backend.transport.get_logout_response)

    def end(self, token: str) -> None:
        """Sign one browser out."""

        async def work():
            async with self.database() as session:
                await self.strategy(session).destroy_token(token)

        self.run(work)

    def end_all(self, user_id: int) -> None:
        """Sign a user out of every browser."""

        async def work():
            async with self.database() as session:
                await session.execute(delete(Session).where(Session.user_id == user_id))

        self.run(work)
