"""Entry point: `python -m viewflare` starts the app (`--reload` for development)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import uvicorn
from uvicorn._subprocess import get_subprocess
from uvicorn.supervisors.basereload import BaseReload

from viewflare.app import create_app
from viewflare.core.config import load_settings


def require_database_url() -> None:
    """Outside development, never fall back on the development database without saying so."""
    if not os.environ.get("VIEWFLARE_DATABASE_URL", "").strip():
        raise SystemExit(
            "ViewFlare cannot start: set VIEWFLARE_DATABASE_URL to your PostgreSQL database "
            "(see .env.example), or use `docker compose up`."
        )


def restart_worker(reloader: BaseReload) -> None:
    """Replace uvicorn's restart on Windows, which sends Ctrl+C to every process of the console,
    so also to the web server of `npm run dev`. Terminate the worker, as uvicorn does elsewhere.
    """
    reloader.process.terminate()
    reloader.process.join()
    reloader.process = get_subprocess(
        config=reloader.config, target=reloader.target, sockets=reloader.sockets
    )
    reloader.process.start()


def main() -> None:
    reload = "--reload" in sys.argv[1:]
    settings = load_settings()  # also reads .env
    if not reload:
        require_database_url()
    if problem := settings.accounts_problem():
        raise SystemExit(f"ViewFlare cannot start: {problem}")
    print(f"ViewFlare API running on http://{settings.host}:{settings.port}/api")
    mode = "on: people sign in" if settings.accounts else "off: no sign-in, this computer only"
    print(f"Accounts mode is {mode}.")
    # Forwarded addresses are only read by the app, when VIEWFLARE_BEHIND_PROXY says so.
    options = {"host": settings.host, "port": settings.port, "proxy_headers": False}
    if not reload:
        uvicorn.run(create_app(settings), **options)
        return
    # Development: restart on code changes. Uvicorn needs an import string to do that.
    if sys.platform == "win32":
        BaseReload.restart = restart_worker
    uvicorn.run(
        "viewflare.app:create_app",
        factory=True,
        reload=True,
        reload_dirs=[str(Path(__file__).parent)],
        **options,
    )


if __name__ == "__main__":
    main()
