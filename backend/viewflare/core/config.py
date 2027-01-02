"""Settings read from the environment and the local .env file."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
DEFAULT_DATA_DIR = "data"
# The database `npm run dev` starts (compose.dev.yaml): on this computer only, throwaway password.
DEV_DATABASE_URL = "postgresql://viewflare:viewflare@127.0.0.1:54329/viewflare_dev"
DEFAULT_IMAP_PORT = 993
# What the public pages say about who runs the service: all needed to turn them on.
PUBLIC_PAGES_SETTINGS = {
    "VIEWFLARE_OPERATOR_NAME": "operator_name",
    "VIEWFLARE_OPERATOR_COUNTRY": "operator_country",
    "VIEWFLARE_CONTACT_EMAIL": "contact_email",
    "VIEWFLARE_BACKUP_DAYS": "backup_days",
}
_EMAIL = re.compile(r"[A-Za-z0-9._+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")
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
    # Accounts mode: people sign in to ViewFlare. Off: no sign-in, one owner, this computer.
    accounts: bool = False
    # The address people open, such as https://viewflare.example.com. Not on localhost: the
    # app is online, behind a tunnel or a proxy.
    public_url: str = ""
    # Only behind a proxy is the client address it forwards believed.
    behind_proxy: bool = False
    # Whoever signs in with this verified Google address first is the owner.
    owner_email: str = field(default="", repr=False)
    # The Google client of the ViewFlare sign-in, from the environment only.
    sign_in_client_id: str = ""
    sign_in_client_secret: str = field(default="", repr=False)

    # Home, privacy, terms and contact pages, readable by anyone, for a service open to others.
    public_pages: bool = False
    # Who runs it, their country and where to write, as those pages show them.
    operator_name: str = ""
    operator_country: str = ""
    contact_email: str = ""
    # For how many days a backup of the database is kept, as the privacy page says.
    backup_days: int = 0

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
        protection off for a loopback one. A public address elsewhere means it is online.
        """
        if self.public_url and urlsplit(self.public_url).hostname not in LOOPBACK_HOSTS:
            return False
        return self.local_only or self.host in LOOPBACK_HOSTS

    @property
    def address(self) -> str:
        """Where people open the app: the public address, else this computer."""
        return self.public_url or f"http://localhost:{self.port}"

    @property
    def sign_in_redirect_uri(self) -> str:
        return f"{self.address}/api/auth/google/callback"

    def accounts_problem(self) -> str | None:
        """Why the app must not start with these settings; None when it may."""
        if self.public_url:
            url = urlsplit(self.public_url)
            if url.scheme not in ("http", "https") or not url.hostname:
                return "VIEWFLARE_PUBLIC_URL must be an address such as https://example.com."
            if url.path or url.query or url.fragment or url.username:
                return "VIEWFLARE_PUBLIC_URL must hold no path: scheme, host and port only."
            if url.scheme != "https" and url.hostname not in LOOPBACK_HOSTS:
                return "VIEWFLARE_PUBLIC_URL must use https."
        if not self.is_local_only:
            if not self.accounts:
                return (
                    "other devices can reach it, so people must sign in: set "
                    "VIEWFLARE_ACCOUNTS=on (see .env.example)."
                )
            if not self.public_url.startswith("https://"):
                return "set VIEWFLARE_PUBLIC_URL to the https address people open."
            if not self.behind_proxy:
                # Without it every visitor is the proxy, and shares one sign-in limit.
                return "set VIEWFLARE_BEHIND_PROXY=on: the https address is that of a proxy."
        if self.behind_proxy and not self.accounts:
            return "a proxy would open it to others: set VIEWFLARE_ACCOUNTS=on."
        if self.accounts:
            needed = {
                "VIEWFLARE_OWNER_EMAIL": self.owner_email,
                "GOOGLE_CLIENT_ID": self.sign_in_client_id,
                "GOOGLE_CLIENT_SECRET": self.sign_in_client_secret,
            }
            missing = [name for name, value in needed.items() if not value]
            if missing:
                return f"accounts mode needs {', '.join(missing)} (see .env.example)."
        return self.public_pages_problem()

    def public_pages_problem(self) -> str | None:
        """Why the public pages cannot be shown; None when they may, or are off."""
        if not self.public_pages:
            return None
        if not self.accounts:
            return "VIEWFLARE_PUBLIC_PAGES=on needs sign-in: set VIEWFLARE_ACCOUNTS=on."
        missing = [name for name, at in PUBLIC_PAGES_SETTINGS.items() if not getattr(self, at)]
        if missing:
            return f"VIEWFLARE_PUBLIC_PAGES=on needs {', '.join(missing)} (see .env.example)."
        if not _EMAIL.fullmatch(self.contact_email):
            return "VIEWFLARE_CONTACT_EMAIL must be an email address such as contact@example.com."
        return None


def _get(env: dict[str, str], name: str, default: str) -> str:
    """Return the value of a setting, or its default when missing or empty."""
    value = env.get(name, "").strip()
    return value or default


def _switch(env: dict[str, str], name: str, default: str = "off") -> bool:
    value = _get(env, name, default).lower()
    if value not in ("on", "off"):
        raise ValueError(f"{name} must be on or off, got {value!r}")
    return value == "on"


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

    backup_text = _get(env, "VIEWFLARE_BACKUP_DAYS", "")
    if backup_text and not (backup_text.isascii() and backup_text.isdigit() and int(backup_text)):
        raise ValueError(f"VIEWFLARE_BACKUP_DAYS must be a number of days, got {backup_text!r}")

    client = ("VIEWFLARE_SIGN_IN_CLIENT_ID", "VIEWFLARE_SIGN_IN_CLIENT_SECRET")
    if not all(_get(env, name, "") for name in client):
        client = ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET")
    # A scheme and a host: neither is case sensitive.
    public_url = _get(env, "VIEWFLARE_PUBLIC_URL", "").rstrip("/").lower()

    return Settings(
        host=_get(env, "VIEWFLARE_HOST", DEFAULT_HOST),
        port=port,
        database_url=_get(env, "VIEWFLARE_DATABASE_URL", DEV_DATABASE_URL),
        data_dir=Path(_get(env, "VIEWFLARE_DATA_DIR", DEFAULT_DATA_DIR)),
        youtube_api_key=_get(env, "YOUTUBE_API_KEY", ""),
        auto_refresh=_switch(env, "VIEWFLARE_AUTO_REFRESH", "on"),
        dev_mode=_get(env, "VIEWFLARE_DEV_MODE", "").lower() in ("1", "true", "on", "yes"),
        local_only=_switch(env, "VIEWFLARE_LOCAL_ONLY"),
        accounts=_switch(env, "VIEWFLARE_ACCOUNTS"),
        public_url=public_url,
        behind_proxy=_switch(env, "VIEWFLARE_BEHIND_PROXY"),
        owner_email=_get(env, "VIEWFLARE_OWNER_EMAIL", "").casefold(),
        sign_in_client_id=_get(env, client[0], ""),
        sign_in_client_secret=_get(env, client[1], ""),
        public_pages=_switch(env, "VIEWFLARE_PUBLIC_PAGES"),
        operator_name=_get(env, "VIEWFLARE_OPERATOR_NAME", ""),
        operator_country=_get(env, "VIEWFLARE_OPERATOR_COUNTRY", ""),
        contact_email=_get(env, "VIEWFLARE_CONTACT_EMAIL", ""),
        backup_days=int(backup_text or 0),
        google_client_id=_get(env, "GOOGLE_CLIENT_ID", ""),
        google_client_secret=_get(env, "GOOGLE_CLIENT_SECRET", ""),
        google_redirect_uri=_get(
            env,
            "GOOGLE_REDIRECT_URI",
            # Online, Google sends people back to the public address.
            f"{public_url or f'http://localhost:{port}'}/api/google/callback",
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
