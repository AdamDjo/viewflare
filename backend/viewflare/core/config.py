"""Settings read from the environment and the local .env file."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
DEFAULT_DATA_DIR = "data"
# The database `npm run dev` starts (compose.dev.yaml): on this computer only, throwaway password.
DEV_DATABASE_URL = "postgresql://viewflare:viewflare@127.0.0.1:54329/viewflare_dev"
DEFAULT_IMAP_PORT = 993
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


@dataclass(frozen=True)
class Settings:
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    # Secret: a PostgreSQL URL may hold a password.
    database_url: str = field(default=DEV_DATABASE_URL, repr=False)
    # Holds the encryption key, when VIEWFLARE_SECRET_KEY does not give one.
    data_dir: Path = Path(DEFAULT_DATA_DIR)
    # Secret: kept out of repr so it never lands in a log or traceback.
    youtube_api_key: str = field(default="", repr=False)
    # Off unless asked for, so tests and scripts never start fetching on their own;
    # load_settings turns it on for the app.
    auto_refresh: bool = False
    # Development only: one database shared by several branches starts even when it holds
    # migrations from another branch (see CONTRIBUTING.md).
    dev_mode: bool = False
    # Set by compose.yaml: the app listens on every interface of its container, but the port is
    # published on this computer only, so the local-only protections must stay on.
    local_only: bool = False
    # Google sign-in for Studio metrics. All secret except the client ID and redirect URI.
    google_client_id: str = ""
    google_client_secret: str = field(default="", repr=False)
    google_redirect_uri: str = ""
    # The user's own TikTok app, to read their public videos. The secret stays out of logs.
    tiktok_client_key: str = ""
    tiktok_client_secret: str = field(default="", repr=False)
    tiktok_redirect_uri: str = ""
    # Fernet key that encrypts the Google tokens stored in the database.
    secret_key: str = field(default="", repr=False)

    # Mailbox that receives the channel aliases, read over IMAP with SSL to count unread emails.
    imap_host: str = ""
    imap_port: int = DEFAULT_IMAP_PORT
    imap_user: str = ""
    imap_password: str = field(default="", repr=False)

    # The user's own Discord webhook for the daily summary. Secret: the URL holds a token.
    discord_webhook_url: str = field(default="", repr=False)

    @property
    def imap_configured(self) -> bool:
        return bool(self.imap_host and self.imap_user and self.imap_password)

    @property
    def google_configured(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret and self.secret_key)

    @property
    def is_local_only(self) -> bool:
        """True when the app can only be reached from this computer.

        VIEWFLARE_LOCAL_ONLY can only declare it for a non-loopback host, never switch the
        protection off for a loopback one.
        """
        return self.local_only or self.host in LOOPBACK_HOSTS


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

    local_only = _get(env, "VIEWFLARE_LOCAL_ONLY", "off").lower()
    if local_only not in ("on", "off"):
        raise ValueError(f"VIEWFLARE_LOCAL_ONLY must be on or off, got {local_only!r}")

    secret_key = _get(env, "VIEWFLARE_SECRET_KEY", "")
    if secret_key:
        from viewflare.core.vault import Vault, VaultError

        try:
            Vault(secret_key)
        except VaultError as exc:
            raise ValueError(f"VIEWFLARE_SECRET_KEY is not valid: {exc}") from exc

    imap_port_text = _get(env, "IMAP_PORT", str(DEFAULT_IMAP_PORT))
    try:
        imap_port = int(imap_port_text)
    except ValueError as exc:
        raise ValueError(f"IMAP_PORT must be a number, got {imap_port_text!r}") from exc
    if not 1 <= imap_port <= 65535:
        raise ValueError(f"IMAP_PORT must be between 1 and 65535, got {imap_port}")

    return Settings(
        host=_get(env, "VIEWFLARE_HOST", DEFAULT_HOST),
        port=port,
        database_url=_get(env, "VIEWFLARE_DATABASE_URL", DEV_DATABASE_URL),
        data_dir=Path(_get(env, "VIEWFLARE_DATA_DIR", DEFAULT_DATA_DIR)),
        youtube_api_key=_get(env, "YOUTUBE_API_KEY", ""),
        auto_refresh=auto_refresh == "on",
        dev_mode=_get(env, "VIEWFLARE_DEV_MODE", "").lower() in ("1", "true", "on", "yes"),
        local_only=local_only == "on",
        google_client_id=_get(env, "GOOGLE_CLIENT_ID", ""),
        google_client_secret=_get(env, "GOOGLE_CLIENT_SECRET", ""),
        google_redirect_uri=_get(
            env, "GOOGLE_REDIRECT_URI", f"http://localhost:{port}/api/google/callback"
        ),
        tiktok_client_key=_get(env, "TIKTOK_CLIENT_KEY", ""),
        tiktok_client_secret=_get(env, "TIKTOK_CLIENT_SECRET", ""),
        tiktok_redirect_uri=_get(
            env, "TIKTOK_REDIRECT_URI", f"http://localhost:{port}/api/tiktok/callback"
        ),
        secret_key=secret_key,
        imap_host=_get(env, "IMAP_HOST", ""),
        imap_port=imap_port,
        imap_user=_get(env, "IMAP_USER", ""),
        imap_password=_get(env, "IMAP_PASSWORD", ""),
        discord_webhook_url=_get(env, "DISCORD_WEBHOOK_URL", ""),
    )
