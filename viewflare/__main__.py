"""Entry point: `python -m viewflare` starts the app."""

from __future__ import annotations

import uvicorn

from viewflare.app import create_app
from viewflare.config import load_settings


def main() -> None:
    settings = load_settings()
    print(f"ViewFlare API running on http://{settings.host}:{settings.port}/api")
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
