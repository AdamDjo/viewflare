"""The web app: a JSON API under /api, and the built web interface at /."""

from __future__ import annotations

import dataclasses
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from viewflare import __version__
from viewflare.accounts import users
from viewflare.accounts.sessions import Sessions
from viewflare.api import (
    access,
    account,
    analytics,
    app_settings,
    auth,
    channels,
    connections,
    google,
    inbox,
    instagram,
    money,
    public_pages,
    system,
    tiktok,
    updates,
    videos,
)
from viewflare.api.deps import Context
from viewflare.channels import records
from viewflare.core import limits, roles
from viewflare.core.config import Settings, load_settings
from viewflare.core.db import SYSTEM, init_db, open_db
from viewflare.core.vault import VaultError, load_or_create_key

# Built by `npm run build` in frontend/; absent in a source checkout until then.
WEB_DIR = Path(__file__).parent / "web"
# The public pages of that same build, shown only with VIEWFLARE_PUBLIC_PAGES=on.
PAGES_DIR = Path(__file__).parent / "web_pages"


def create_app(
    settings: Settings | None = None, web_dir: Path = WEB_DIR, pages_dir: Path = PAGES_DIR
) -> FastAPI:
    settings = settings or load_settings()
    problem = settings.accounts_problem()
    if problem:
        raise SystemExit(f"ViewFlare cannot start: {problem}")
    if not settings.secret_key:
        # No key in .env: keep one in a file of the data folder, created on first start.
        try:
            key = load_or_create_key(settings.data_dir)
        except VaultError as exc:
            raise SystemExit(f"ViewFlare cannot start: {exc}") from None
        settings = dataclasses.replace(settings, secret_key=key)

    # The configured login owns the schema and only runs the migrations: everything else
    # connects as the app's own login, which row level security holds.
    owner_url, password = settings.database_url, roles.password_for(settings.secret_key)
    settings = dataclasses.replace(settings, database_url=roles.app_url(owner_url, password))

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        init_db(owner_url, dev_mode=settings.dev_mode, app_password=password)
        with open_db(settings.database_url, SYSTEM) as conn:
            roles.require_confined(conn)
            users.owner(conn)
        yield  # what is scheduled runs in the worker, a process of its own

    app = FastAPI(
        title="ViewFlare",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        swagger_ui_oauth2_redirect_url=None,  # it would be a page outside /api
        openapi_url="/api/openapi.json",
    )
    app.state.settings = settings

    @app.exception_handler(records.Refused)
    async def refused(request: Request, exc: records.Refused):
        error = {"field": exc.field, "message": exc.message}
        return JSONResponse({"detail": error}, status_code=exc.status)

    @app.exception_handler(limits.Reached)
    async def limit_reached(request: Request, exc: limits.Reached):
        error = {"field": None, "message": exc.message, "until": exc.until}
        return JSONResponse({"detail": error}, status_code=exc.status)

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

    sessions = Sessions(settings)
    app.add_middleware(access.Guard, settings=settings, sessions=sessions)

    ctx = Context(settings)
    app.include_router(system.health_router())
    app.include_router(auth.router(ctx, sessions))
    app.include_router(account.router(ctx, sessions))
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
        updates,
    ):
        app.include_router(area.router(ctx))
    app.include_router(system.unknown_router())  # last: it catches every other /api path
    if settings.public_pages:  # before the static files, which would answer `/` themselves
        pages = public_pages.load(settings, web_dir, pages_dir)
        app.include_router(public_pages.router(settings, sessions, pages))
    if (web_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")
    return app
