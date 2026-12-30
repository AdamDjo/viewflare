"""The web app: a JSON API under /api, and the built web interface at /."""

from __future__ import annotations

import dataclasses
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from viewflare import __version__
from viewflare.api import (
    analytics,
    app_settings,
    channels,
    connections,
    google,
    inbox,
    instagram,
    money,
    system,
    tiktok,
    videos,
)
from viewflare.api.deps import Context
from viewflare.channels import records
from viewflare.core.config import LOOPBACK_HOSTS, Settings, load_settings
from viewflare.core.db import init_db
from viewflare.core.vault import VaultError, load_or_create_key
from viewflare.jobs import scheduler


def _is_loopback_host_header(host: str) -> bool:
    """Whether a Host header names this computer, with or without a port."""
    return re.sub(r":\d+$", "", host).strip("[]") in LOOPBACK_HOSTS


# Built by `npm run build` in frontend/; absent in a source checkout until then.
WEB_DIR = Path(__file__).parent / "web"


def create_app(settings: Settings | None = None, web_dir: Path = WEB_DIR) -> FastAPI:
    settings = settings or load_settings()
    if not settings.secret_key:
        # No key in .env: keep one in a file of the data folder, created on first start.
        try:
            key = load_or_create_key(settings.data_dir)
        except VaultError as exc:
            raise SystemExit(f"ViewFlare cannot start: {exc}") from None
        settings = dataclasses.replace(settings, secret_key=key)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        init_db(settings.database_url, dev_mode=settings.dev_mode)
        refresher = None
        if settings.auto_refresh:
            # Always started: Google and the mailbox can be set up in Settings later on.
            refresher = scheduler.AutoRefresh(
                settings.database_url, settings.youtube_api_key, settings
            )
            refresher.start()
        try:
            yield
        finally:
            if refresher:
                refresher.stop()

    app = FastAPI(
        title="ViewFlare",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.settings = settings

    @app.exception_handler(records.Refused)
    async def refused(request: Request, exc: records.Refused):
        error = {"field": exc.field, "message": exc.message}
        return JSONResponse({"detail": error}, status_code=exc.status)

    @app.middleware("http")
    async def this_computer_only(request: Request, call_next):
        """On a local-only app, refuse an API call made under a foreign host name.

        ViewFlare has no login: without this, a web site whose name is rebound to 127.0.0.1
        could read the data. /api/health holds no data and stays open to healthchecks.
        """
        # The routed path: `request.url` is rebuilt from the Host header being checked.
        path = request.scope["path"].removeprefix(request.scope.get("root_path", ""))
        if (
            settings.is_local_only
            and (path == "/api" or path.startswith("/api/"))
            and path != "/api/health"
            and not _is_loopback_host_header(request.headers.get("host", ""))
        ):
            error = {"field": None, "message": "ViewFlare only answers on this computer."}
            return JSONResponse({"detail": error}, status_code=403)
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        """Same answer as FastAPI's, minus the submitted values: a form may hold a password."""
        path = request.url.path
        if not (path.startswith("/api/connections") or path.endswith("/instagram")):
            return await request_validation_exception_handler(request, exc)
        errors = [
            {"loc": e.get("loc"), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()
        ]
        return JSONResponse({"detail": errors}, status_code=422)

    ctx = Context(settings)
    app.include_router(system.health_router())
    for area in (
        tiktok,
        channels,
        app_settings,
        google,
        instagram,
        connections,
        money,
        analytics,
        videos,
        inbox,
    ):
        app.include_router(area.router(ctx))
    app.include_router(system.unknown_router())  # last: it catches every other /api path
    if (web_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")
    return app
