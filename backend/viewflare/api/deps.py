"""What routes of several areas share: errors, guards and the settings in use."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Annotated
from urllib.parse import urlparse

from fastapi import Depends, HTTPException, Request
from starlette.datastructures import Headers

from viewflare.accounts import users
from viewflare.channels import connections
from viewflare.core import switch
from viewflare.core.config import Settings
from viewflare.core.db import SYSTEM, Connection, open_db, snapshot


def bad_request(field: str | None, message: str, status: int = 422) -> HTTPException:
    """An error the form can show next to the field it concerns."""
    return HTTPException(status_code=status, detail={"field": field, "message": message})


def from_another_page(headers: Headers) -> bool:
    """Whether a browser says this request comes from a page that is not the app's."""
    if headers.get("sec-fetch-site") == "cross-site":
        return True
    origin = headers.get("origin")
    return origin is not None and urlparse(origin).netloc != headers.get("host", "")


def current_user(request: Request) -> users.CurrentUser:
    """Who makes this request: the signed-in user, or the owner in local mode."""
    user = getattr(request.state, "user", None)
    if user is None:
        settings = request.app.state.settings
        if settings.accounts:  # the guard lets nobody else through
            raise HTTPException(status_code=401, detail="Sign in to ViewFlare.")
        # Nobody signs in or out of a local app: the owner is read once.
        user = getattr(request.app.state, "local_owner", None)
        if user is None:
            with open_db(settings.database_url, SYSTEM) as conn:
                user = request.app.state.local_owner = users.owner(conn)
    return user


# For a route's parameter: `user: SignedIn`.
SignedIn = Annotated[users.CurrentUser, Depends(current_user)]


def server_owner(user: SignedIn) -> users.CurrentUser:
    """For what belongs to the whole server: its clients, keys and mailbox."""
    if not user.is_owner:
        raise bad_request(None, "Only the owner of this ViewFlare can do this.", status=403)
    return user


def no_youtube_key(user: users.CurrentUser) -> str:
    """Why YouTube cannot be read: only the owner is told where to set it up."""
    if user.is_owner:
        return "Add your YouTube key in Settings, under Connections."
    return "YouTube is not set up on this ViewFlare yet."


class Context:
    """The app's settings and what every area does with them."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def db(self, user: users.CurrentUser) -> AbstractContextManager[Connection]:
        """The database as this user sees it."""
        return open_db(self.settings.database_url, user.id)

    def current(self, conn: Connection) -> Settings:
        """The settings now: `.env` values, else the ones saved in Settings > Connections."""
        return connections.effective(conn, self.settings)

    def same_site_only(self, request: Request) -> None:
        """Refuse changes that come from another web page.

        A browser's Origin must be the app itself; the Host of a local-only app is already
        checked for every API route.
        """
        if from_another_page(request.headers):
            raise bad_request(None, "This request came from another web page.", status=403)

    def local_changes_only(self, request: Request) -> None:
        """Secrets are only entered on this computer: they are the whole server's."""
        self.same_site_only(request)
        if not self.settings.is_local_only:
            raise bad_request(
                None, "Set this up on the computer running ViewFlare, or in .env.", status=403
            )

    def need_network(self, conn: Connection, network: str, field: str | None = None) -> None:
        """Refuse what would call a network that is off."""
        if not switch.network_on(conn, network):
            label = switch.LABELS[network]
            raise bad_request(field, f"{label} is turned off in Settings.", status=409)

    def youtube_figures(self, user: users.CurrentUser, build: Callable[[Connection], list]) -> dict:
        """What one of the YouTube-only reads answers: no channel while YouTube is off."""
        # One snapshot, so the figures of one answer agree with each other.
        with self.db(user) as conn, snapshot(conn):
            return {"channels": build(conn) if switch.network_on(conn, "youtube") else []}
