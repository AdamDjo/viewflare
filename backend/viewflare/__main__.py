"""Entry point: `python -m viewflare` starts the app (`--reload` for development)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import uvicorn
from dotenv import load_dotenv

from viewflare.app import create_app
from viewflare.config import load_settings

DEV_DB_PATH = "data/dev.db"


def use_dev_database() -> None:
    """Development never touches the real database, unless VIEWFLARE_DB_PATH says which one."""
    load_dotenv(Path.cwd() / ".env", override=False)
    if not os.environ.get("VIEWFLARE_DB_PATH", "").strip():
        os.environ["VIEWFLARE_DB_PATH"] = DEV_DB_PATH


def main() -> None:
    reload = "--reload" in sys.argv[1:]
    if reload:
        use_dev_database()
    settings = load_settings()
    print(f"ViewFlare API running on http://{settings.host}:{settings.port}/api")
    if not settings.is_local_only:
        print(
            f"Warning: VIEWFLARE_HOST={settings.host} makes ViewFlare reachable from other "
            "devices, and it has no login yet. Keep it on 127.0.0.1 unless a password-protected "
            "proxy sits in front of it."
        )
    if not reload:
        uvicorn.run(create_app(settings), host=settings.host, port=settings.port)
        return
    # Development: restart on code changes. Uvicorn needs an import string to do that.
    uvicorn.run(
        "viewflare.app:create_app",
        factory=True,
        reload=True,
        reload_dirs=[str(Path(__file__).parent)],
        host=settings.host,
        port=settings.port,
    )


if __name__ == "__main__":
    main()
