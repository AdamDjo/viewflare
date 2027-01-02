"""Entry point.

`python -m viewflare` starts the web app and, beside it, the worker that runs the automatic
updates (`--reload` for development). Docker runs the two apart: `python -m viewflare web`
and `python -m viewflare worker`.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import uvicorn
from uvicorn._subprocess import get_subprocess
from uvicorn.supervisors.basereload import BaseReload

from viewflare.app import create_app
from viewflare.core.config import Settings, load_settings
from viewflare.jobs import companion, worker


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


USAGE = "Usage: python -m viewflare [web | worker [--check]] [--reload]"


def run_worker(options: list[str]) -> None:
    if "--check" in options:  # the health check of the worker's container
        raise SystemExit(0 if worker.healthy() else 1)
    with_parent = "--with-parent" in options
    if not with_parent:  # else the web app has already checked
        load_settings()  # also reads .env
        require_database_url()
    worker.run(with_parent=with_parent)


def main() -> None:
    args = sys.argv[1:]
    command = args[0] if args and not args[0].startswith("-") else ""
    if command == "worker":
        run_worker(args[1:])
        return
    if command not in ("", "web"):
        raise SystemExit(USAGE)
    reload = "--reload" in args
    settings = load_settings()  # also reads .env
    if not reload:
        require_database_url()
    if problem := settings.accounts_problem():
        raise SystemExit(f"ViewFlare cannot start: {problem}")
    print(f"ViewFlare API running on http://{settings.host}:{settings.port}/api")
    mode = "on: people sign in" if settings.accounts else "off: no sign-in, this computer only"
    print(f"Accounts mode is {mode}.")
    beside = None if command == "web" else companion.Companion(reload=reload)
    if beside:
        beside.start()
    try:
        serve(settings, reload)
    finally:
        if beside:
            beside.stop()


def serve(settings: Settings, reload: bool) -> None:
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
