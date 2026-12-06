"""Google and mailbox settings entered in the app (Settings > Connections).

Values set in `.env` win. Otherwise the values saved here are used, so everything works with
either source and without a restart: callers pass their settings through `effective`.

Secrets are encrypted with the secret key before they reach the database. Nothing in this
module returns a secret, logs one, or puts one in an error message.
"""

from __future__ import annotations

import dataclasses
import json
import sqlite3
from datetime import UTC, datetime

from viewflare import emails
from viewflare.config import DEFAULT_IMAP_PORT, Settings
from viewflare.vault import Vault, VaultError

SECRET_KEYS = {"google_client_secret", "imap_password"}
KEYS = (
    "google_client_id",
    "google_client_secret",
    "imap_host",
    "imap_port",
    "imap_user",
    "imap_password",
)
GOOGLE_KEYS = ("google_client_id", "google_client_secret")
IMAP_KEYS = ("imap_host", "imap_port", "imap_user", "imap_password")

# Google's client file is a few hundred bytes; anything bigger is not it.
MAX_CLIENT_FILE_BYTES = 16 * 1024
MAX_VALUE_CHARS = 512

# Mail provider by the domain of the address. Anything else: imap.<domain>.
IMAP_HOSTS = {
    "gmail.com": "imap.gmail.com",
    "googlemail.com": "imap.gmail.com",
    "outlook.com": "outlook.office365.com",
    "hotmail.com": "outlook.office365.com",
    "live.com": "outlook.office365.com",
    "office365.com": "outlook.office365.com",
    "yahoo.com": "imap.mail.yahoo.com",
    "icloud.com": "imap.mail.me.com",
    "me.com": "imap.mail.me.com",
    "hostinger.com": "imap.hostinger.com",
}


class SetupError(ValueError):
    """A value the user gave is not usable. The message is safe to show: no secret in it."""


def guess_imap_host(address: str) -> str:
    """The IMAP server for an email address, guessed from its domain; "" when there is none."""
    domain = address.strip().lower().rpartition("@")[2].strip(".")
    if not domain or "." not in domain:
        return ""
    return IMAP_HOSTS.get(domain, f"imap.{domain}")


# --- Stored values -----------------------------------------------------------------------


def _vault(settings: Settings) -> Vault | None:
    return Vault(settings.secret_key) if settings.secret_key else None


def read_stored(conn: sqlite3.Connection, settings: Settings) -> dict[str, str]:
    """Stored values, decrypted. A secret that cannot be read (changed key) is left out."""
    vault = _vault(settings)
    values: dict[str, str] = {}
    for row in conn.execute("SELECT key, value, secret FROM app_settings"):
        if row["key"] not in KEYS:
            continue
        if row["secret"]:
            if vault is None:
                continue
            try:
                values[row["key"]] = vault.decrypt(row["value"])
            except VaultError:
                continue
        else:
            values[row["key"]] = row["value"]
    return values


def save(conn: sqlite3.Connection, settings: Settings, values: dict[str, str]) -> None:
    vault = _vault(settings)
    if vault is None:
        raise SetupError("ViewFlare has no secret key to protect the values with.")
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    with conn:
        for key, value in values.items():
            if key not in KEYS:
                raise KeyError(key)
            secret = key in SECRET_KEYS
            conn.execute(
                "INSERT OR REPLACE INTO app_settings (key, value, secret, updated_at) "
                "VALUES (?, ?, ?, ?)",
                (key, vault.encrypt(value) if secret else value, int(secret), now),
            )


def forget(conn: sqlite3.Connection, keys: tuple[str, ...]) -> None:
    with conn:
        conn.executemany("DELETE FROM app_settings WHERE key = ?", [(key,) for key in keys])


# --- Resolution: .env first, then what was saved in the app ------------------------------


def google_source(settings: Settings) -> str | None:
    return "env" if settings.google_client_id and settings.google_client_secret else None


def imap_source(settings: Settings) -> str | None:
    return "env" if settings.imap_configured else None


def effective(conn: sqlite3.Connection, settings: Settings) -> Settings:
    """The settings to use now: `.env` values as they are, the saved ones where `.env` is empty."""
    stored = read_stored(conn, settings)
    changes: dict[str, object] = {}
    if google_source(settings) is None and all(key in stored for key in GOOGLE_KEYS):
        changes.update({key: stored[key] for key in GOOGLE_KEYS})
    if imap_source(settings) is None and all(
        key in stored for key in ("imap_host", "imap_user", "imap_password")
    ):
        changes.update({key: stored[key] for key in ("imap_host", "imap_user", "imap_password")})
        try:
            changes["imap_port"] = int(stored.get("imap_port", DEFAULT_IMAP_PORT))
        except ValueError:
            changes["imap_port"] = DEFAULT_IMAP_PORT
    return dataclasses.replace(settings, **changes) if changes else settings


# --- What the pages may see: states and non-secret fields only ---------------------------


def _google_problem(conn: sqlite3.Connection) -> str | None:
    broken = conn.execute(
        "SELECT COUNT(*) FROM google_connections WHERE needs_reconnect = 1"
    ).fetchone()[0]
    if broken:
        return "A channel must be connected to Google again."
    failed = conn.execute(
        "SELECT studio_error FROM google_connections WHERE studio_error IS NOT NULL LIMIT 1"
    ).fetchone()
    return failed["studio_error"] if failed else None


LOST_MESSAGE = (
    "The saved password or secret can't be read (the secret key changed). Set it up again."
)


def _unreadable_secrets(conn: sqlite3.Connection, settings: Settings) -> set[str]:
    """Keys of saved secrets that exist but cannot be decrypted with the current key."""
    readable = read_stored(conn, settings)
    return {
        row["key"]
        for row in conn.execute("SELECT key FROM app_settings WHERE secret = 1")
        if row["key"] not in readable
    }


def status(conn: sqlite3.Connection, base: Settings) -> dict:
    """The state of both connections. Never a secret: only whether one is set."""
    now = effective(conn, base)
    stored = read_stored(conn, base)

    lost = _unreadable_secrets(conn, base)
    google_from = google_source(base) or ("app" if now.google_configured else None)
    google_error = _google_problem(conn) if google_from else None
    if lost and not google_from and "google_client_secret" in lost:
        google_error = LOST_MESSAGE
    google = {
        "state": "error" if google_error else ("ready" if google_from else "not_set_up"),
        "source": google_from,
        "error": google_error,
        "client_id": now.google_client_id,
        "secret_set": bool(now.google_client_secret),
        "redirect_uri": base.google_redirect_uri,
    }

    imap_from = imap_source(base) or ("app" if now.imap_configured else None)
    run = emails.last_run(conn) if imap_from else None
    imap_error = run["message"] if run and run["finished_at"] and not run["ok"] else None
    if lost and not imap_from and "imap_password" in lost:
        imap_error = LOST_MESSAGE
    mailbox = {
        "state": "error" if imap_error else ("ready" if imap_from else "not_set_up"),
        "source": imap_from,
        "error": imap_error,
        "user": now.imap_user,
        "host": now.imap_host,
        "port": now.imap_port,
        "password_set": bool(now.imap_password),
        "stored_password": "imap_password" in stored,
    }
    return {"google": google, "mailbox": mailbox}


# --- Google client file ------------------------------------------------------------------


def parse_client_file(raw: bytes) -> tuple[str, str]:
    """The client ID and secret in the `client_secret_*.json` file Google lets you download."""
    if len(raw) > MAX_CLIENT_FILE_BYTES:
        raise SetupError("This file is too big to be the one Google gave you.")
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError):
        raise SetupError("This file is not JSON. Use the file downloaded from Google.") from None
    if not isinstance(data, dict):
        raise SetupError("This is not a Google client file.")
    if "web" not in data:
        if "installed" in data:
            raise SetupError(
                'This is a "Desktop app" client. Create an OAuth client of type '
                '"Web application" instead.'
            )
        raise SetupError("This is not a Google client file.")
    web = data["web"]
    client_id = web.get("client_id") if isinstance(web, dict) else None
    client_secret = web.get("client_secret") if isinstance(web, dict) else None
    if not isinstance(client_id, str) or not isinstance(client_secret, str):
        raise SetupError("This Google file has no client ID or no client secret.")
    return clean_google(client_id, client_secret)


def clean_google(client_id: str, client_secret: str) -> tuple[str, str]:
    client_id, client_secret = client_id.strip(), client_secret.strip()
    if not client_id or not client_secret:
        raise SetupError("Both the client ID and the client secret are needed.")
    for value in (client_id, client_secret):
        if len(value) > MAX_VALUE_CHARS or any(char.isspace() for char in value):
            raise SetupError("The client ID or secret does not look right.")
    return client_id, client_secret


def clean_mailbox(user: str, host: str, port: int) -> tuple[str, str, int]:
    user, host = user.strip(), host.strip().lower()
    if not user or len(user) > 254 or any(char.isspace() for char in user):
        raise SetupError("Enter the email address of the mailbox.")
    host = host or guess_imap_host(user)
    if not host or len(host) > 253 or any(char.isspace() or char in "/:@" for char in host):
        raise SetupError("Enter the IMAP server, such as imap.example.com.")
    if not 1 <= port <= 65535:
        raise SetupError("The port must be between 1 and 65535.")
    return user, host, port
