"""The web app: a JSON API under /api, and the built web interface at /."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles

from viewflare import __version__
from viewflare.config import Settings, load_settings
from viewflare.db import connect, init_db

# Built by `npm run build` in frontend/; absent in a source checkout until then.
WEB_DIR = Path(__file__).parent / "web"


def create_app(settings: Settings | None = None, web_dir: Path = WEB_DIR) -> FastAPI:
    settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        init_db(settings.db_path)
        yield

    app = FastAPI(
        title="ViewFlare",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.settings = settings

    api = APIRouter(prefix="/api")

    @api.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @api.get("/channels")
    def channels() -> list[dict[str, object]]:
        """Active (not archived) channels, oldest first."""
        conn = connect(settings.db_path)
        try:
            rows = conn.execute(
                "SELECT id, name, email_alias FROM channels "
                "WHERE archived_at IS NULL ORDER BY created_at, id"
            ).fetchall()
        finally:
            conn.close()
        return [dict(row) for row in rows]

    # Unknown API paths answer in JSON instead of falling through to the web interface.
    @api.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def unknown_api_path(path: str) -> None:
        raise HTTPException(status_code=404, detail=f"No API endpoint at /api/{path}")

    app.include_router(api)
    if (web_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")
    return app
