"""The guard in front of the whole API: every route, existing or new, goes through it.

In accounts mode a request without a session is refused, except on the few paths below.
Local mode has no sign-in: its protections are that only this computer is answered.
"""

from __future__ import annotations

import re

from starlette.concurrency import run_in_threadpool
from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from viewflare.accounts.sessions import Sessions
from viewflare.api.deps import from_another_page
from viewflare.core.config import LOOPBACK_HOSTS, Settings

# Open without a session: the health check, and what signing in needs. Exact paths.
OPEN_PATHS = {
    "/api/health",
    "/api/auth/session",
    "/api/auth/google/start",
    "/api/auth/google/callback",
}
READING = {"GET", "HEAD", "OPTIONS"}


def _is_loopback_host_header(host: str) -> bool:
    """Whether a Host header names this computer, with or without a port."""
    return re.sub(r":\d+$", "", host).strip("[]") in LOOPBACK_HOSTS


def _refusal(status: int, message: str) -> JSONResponse:
    return JSONResponse({"detail": {"field": None, "message": message}}, status_code=status)


class Guard:
    def __init__(self, app: ASGIApp, settings: Settings, sessions: Sessions) -> None:
        self.app = app
        self.settings = settings
        self.sessions = sessions

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        # The routed path: `request.url` is rebuilt from the Host header being checked.
        path = scope["path"].removeprefix(scope.get("root_path", ""))
        if not (path == "/api" or path.startswith("/api/")) or path == "/api/health":
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":  # none exists: a new one starts closed
            await send({"type": "websocket.close", "code": 1008})
            return

        connection = HTTPConnection(scope)
        # A web site whose name is rebound to 127.0.0.1 must not reach a local app.
        if self.settings.is_local_only and not _is_loopback_host_header(
            connection.headers.get("host", "")
        ):
            refusal = _refusal(403, "ViewFlare only answers on this computer.")
            await refusal(scope, receive, send)
            return
        if scope["method"] not in READING and from_another_page(connection.headers):
            refusal = _refusal(403, "This request came from another web page.")
            await refusal(scope, receive, send)
            return

        if self.settings.accounts and path not in OPEN_PATHS:
            token = connection.cookies.get(self.sessions.cookie, "")
            user = await run_in_threadpool(self.sessions.user, token)
            # Guests only come in while invitations are allowed.
            if user is None or not (user.is_owner or self.settings.dev_invitations):
                refusal = _refusal(401, "Sign in to ViewFlare.")
                await refusal(scope, receive, send)
                return
            scope.setdefault("state", {})["user"] = user
        await self.app(scope, receive, send)
