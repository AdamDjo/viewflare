"""Settings read from the environment and the local .env file."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
DEFAULT_DB_PATH = "data/viewflare.db"
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


@dataclass(frozen=True)
class Settings:
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    db_path: Path = Path(DEFAULT_DB_PATH)
    # Secret: kept out of repr so it never lands in a log or traceback.
    youtube_api_key: str = field(default="", repr=False)
    # Off unless asked for, so tests and scripts never start fetching on their own;
    # load_settings turns it on for the app.
    auto_refresh: bool = False

    @property
    def is_local_only(self) -> bool:
        """True when the app only listens on this computer."""
        return self.host in LOOPBACK_HOSTS


def _get(env: dict[str, str], name: str, default: str) -> str:
    """Return the value of a setting, or its default when missing or empty."""
    value = env.get(name, "").strip()
    return value or default


def load_settings(env: dict[str, str] | None = None, *, dotenv: bool = True) -> Settings:
    """Build the settings.

    Values come from `env` (the process environment by default). A `.env` file in the
    current directory is loaded first; it never overrides variables already set.
    """
    if env is None:
        if dotenv:
            load_dotenv(Path.cwd() / ".env", override=False)
        env = dict(os.environ)

    port_text = _get(env, "VIEWFLARE_PORT", str(DEFAULT_PORT))
    try:
        port = int(port_text)
    except ValueError as exc:
        raise ValueError(f"VIEWFLARE_PORT must be a number, got {port_text!r}") from exc
    if not 1 <= port <= 65535:
        raise ValueError(f"VIEWFLARE_PORT must be between 1 and 65535, got {port}")

    auto_refresh = _get(env, "VIEWFLARE_AUTO_REFRESH", "on").lower()
    if auto_refresh not in ("on", "off"):
        raise ValueError(f"VIEWFLARE_AUTO_REFRESH must be on or off, got {auto_refresh!r}")

    return Settings(
        host=_get(env, "VIEWFLARE_HOST", DEFAULT_HOST),
        port=port,
        db_path=Path(_get(env, "VIEWFLARE_DB_PATH", DEFAULT_DB_PATH)),
        youtube_api_key=_get(env, "YOUTUBE_API_KEY", ""),
        auto_refresh=auto_refresh == "on",
    )
