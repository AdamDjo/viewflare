"""What routes of several areas share: errors, guards and the settings in use."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from urllib.parse import urlparse

from fastapi import HTTPException, Request

from viewflare.channels import connections
from viewflare.core import switch
from viewflare.core.config import Settings
from viewflare.core.db import open_db


def bad_request(field: str | None, message: str, status: int = 422) -> HTTPException:
    """An error the form can show next to the field it concerns."""
    return HTTPException(status_code=status, detail={"field": field, "message": message})


class Context:
    """The app's settings and what every area does with them."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def current(self, conn: sqlite3.Connection) -> Settings:
        """The settings now: `.env` values, else the ones saved in Settings > Connections."""
        return connections.effective(conn, self.settings)

    def same_site_only(self, request: Request) -> None:
        """Refuse changes that come from another web page.

        A browser's Origin must be the app itself; the Host of a local-only app is already
        checked for every API route.
        """
        if request.headers.get("sec-fetch-site") == "cross-site":
            raise bad_request(None, "This request came from another web page.", status=403)
        origin = request.headers.get("origin")
        if origin is not None and urlparse(origin).netloc != request.headers.get("host", ""):
            raise bad_request(None, "This request came from another web page.", status=403)

    def local_changes_only(self, request: Request) -> None:
        """Secrets are only entered on this computer: ViewFlare has no login to protect them."""
        self.same_site_only(request)
        if not self.settings.is_local_only:
            raise bad_request(
                None, "Set this up on the computer running ViewFlare, or in .env.", status=403
            )

    def need_network(
        self, conn: sqlite3.Connection, network: str, field: str | None = None
    ) -> None:
        """Refuse what would call a network that is off."""
        if not switch.network_on(conn, network):
            label = switch.LABELS[network]
            raise bad_request(field, f"{label} is turned off in Settings.", status=409)

    def youtube_figures(self, build: Callable[[sqlite3.Connection], list]) -> dict:
        """What one of the YouTube-only reads answers: no channel while YouTube is off."""
        with open_db(self.settings.db_path) as conn:
            conn.execute("BEGIN")  # Keep the figures of one answer in one snapshot.
            return {"channels": build(conn) if switch.network_on(conn, "youtube") else []}
