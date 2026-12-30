"""Settings entered in the app (Settings > Connections), of two kinds.

The server's (Google client, YouTube key, mailbox) are the same for everybody and only the
owner sees or changes them; they are in `server_settings`. A user's own (Discord) are in
`app_settings`. The mailbox and the Discord webhook of `.env` are the owner's: for any other
user they do not exist.

Values set in `.env` win. Otherwise the values saved here are used, so everything works with
either source and without a restart: callers pass their settings through `effective`.

Secrets are encrypted with the secret key before they reach the database. Nothing in this
module returns a secret, logs one, or puts one in an error message.
"""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime

from viewflare.core import switch
from viewflare.core.config import DEFAULT_IMAP_PORT, Settings
from viewflare.core.db import Connection, transaction
from viewflare.core.vault import Vault, VaultError
from viewflare.inbox import emails
from viewflare.platforms import discord_api

SECRET_KEYS = {"google_client_secret", "imap_password", "youtube_api_key", "discord_webhook_url"}
GOOGLE_KEYS = ("google_client_id", "google_client_secret")
IMAP_KEYS = ("imap_host", "imap_port", "imap_user", "imap_password")
YOUTUBE_KEYS = ("youtube_api_key",)
DISCORD_KEYS = ("discord_webhook_url", "discord_time")
# Set once the user says the Google Cloud APIs are turned on (step 1 of the assistant).
APIS_FLAG = "setup_apis_enabled"
SERVER_KEYS = (*GOOGLE_KEYS, *IMAP_KEYS, *YOUTUBE_KEYS, APIS_FLAG)
USER_KEYS = DISCORD_KEYS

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


def is_owner(conn: Connection) -> bool:
    """Whether the connection works for the owner of the server."""
    return conn.execute("SELECT viewflare_is_owner()").fetchone()[0]


def own_base(conn: Connection, settings: Settings) -> Settings:
    """The `.env` settings as they apply to this user."""
    if is_owner(conn):
        return settings
    return dataclasses.replace(
        settings, discord_webhook_url="", imap_host="", imap_user="", imap_password=""
    )


def read_stored(conn: Connection, settings: Settings) -> dict[str, str]:
    """The server's values and the user's own, decrypted. A secret that cannot be read
    (changed key) is left out, and so is the mailbox for anyone but the owner."""
    vault = _vault(settings)
    owner = is_owner(conn)
    values: dict[str, str] = {}
    for row in _rows(conn):
        if row["key"] in IMAP_KEYS and not owner:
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


def _rows(conn: Connection) -> list:
    """Every stored value of this server and this user."""
    server = conn.execute("SELECT key, value, secret FROM server_settings").fetchall()
    own = conn.execute(
        "SELECT key, value, secret FROM app_settings WHERE user_id = viewflare_user_id()"
    ).fetchall()
    return [row for row in server if row["key"] in SERVER_KEYS] + [
        row for row in own if row["key"] in USER_KEYS
    ]


def save(conn: Connection, settings: Settings, values: dict[str, str]) -> None:
    vault = _vault(settings)
    if vault is None:
        raise SetupError("ViewFlare has no secret key to protect the values with.")
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    with transaction(conn):
        for key, value in values.items():
            table, unique = _table(key)
            secret = key in SECRET_KEYS
            conn.execute(
                f"INSERT INTO {table} (key, value, secret, updated_at) "
                f"VALUES (%s, %s, %s, %s) ON CONFLICT ({unique}) DO UPDATE SET "
                "value = excluded.value, secret = excluded.secret, "
                "updated_at = excluded.updated_at",
                (key, vault.encrypt(value) if secret else value, secret, now),
            )


def _table(key: str) -> tuple[str, str]:
    """Where a setting lives, and what is unique there."""
    if key in SERVER_KEYS:
        return "server_settings", "key"
    if key in USER_KEYS:
        return "app_settings", "user_id, key"
    raise KeyError(key)


def forget(conn: Connection, keys: tuple[str, ...]) -> None:
    with transaction(conn):
        for key in keys:
            table = _table(key)[0]
            mine = " AND user_id = viewflare_user_id()" if table == "app_settings" else ""
            conn.execute(f"DELETE FROM {table} WHERE key = %s{mine}", (key,))


# --- Resolution: .env first, then what was saved in the app ------------------------------


def google_source(settings: Settings) -> str | None:
    return "env" if settings.google_client_id and settings.google_client_secret else None


def imap_source(settings: Settings) -> str | None:
    return "env" if settings.imap_configured else None


def effective(conn: Connection, settings: Settings) -> Settings:
    """The settings to use now for this user: `.env` values as they are, the saved ones where
    `.env` is empty."""
    settings = own_base(conn, settings)
    stored = read_stored(conn, settings)
    changes: dict[str, object] = {}
    if not settings.youtube_api_key and stored.get("youtube_api_key"):
        changes["youtube_api_key"] = stored["youtube_api_key"]
    if not settings.discord_webhook_url and stored.get("discord_webhook_url"):
        changes["discord_webhook_url"] = stored["discord_webhook_url"]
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


def _google_problem(conn: Connection) -> str | None:
    broken = conn.execute(
        "SELECT COUNT(*) FROM google_connections WHERE user_id = viewflare_user_id() "
        "AND needs_reconnect"
    ).fetchone()[0]
    if broken:
        return "A channel must be connected to Google again."
    failed = conn.execute(
        "SELECT studio_error FROM google_connections WHERE user_id = viewflare_user_id() "
        "AND studio_error IS NOT NULL "
        "ORDER BY account_id LIMIT 1"
    ).fetchone()
    return failed["studio_error"] if failed else None


LOST_MESSAGE = (
    "The saved password or secret can't be read (the secret key changed). Set it up again."
)


def _unreadable_secrets(conn: Connection, settings: Settings) -> set[str]:
    """Keys of saved secrets that exist but cannot be decrypted with the current key."""
    readable = read_stored(conn, settings)
    return {row["key"] for row in _rows(conn) if row["secret"] and row["key"] not in readable}


def status(conn: Connection, base: Settings) -> dict:
    """The state of the connections. Never a secret: only whether one is set. A user who is
    not the owner learns only what they can use, never what the server is set up with."""
    owner = is_owner(conn)
    base = own_base(conn, base)
    now = effective(conn, base)
    stored = read_stored(conn, base)

    lost = _unreadable_secrets(conn, base)
    youtube_from = "env" if base.youtube_api_key else ("app" if now.youtube_api_key else None)
    youtube_lost = bool(lost and not youtube_from and "youtube_api_key" in lost)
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
    youtube = {
        "state": "error" if youtube_lost else ("ready" if youtube_from else "not_set_up"),
        "source": youtube_from,
        "error": LOST_MESSAGE if youtube_lost else None,
        "key_set": bool(now.youtube_api_key),
    }
    channels = channel_states(conn)
    discord = _discord(conn, base, now, stored, lost)
    if not owner:
        return _guest_status(google_from, _google_problem(conn), youtube_from, discord, channels)
    return {
        "server": True,
        "google": google,
        "mailbox": mailbox,
        "youtube": youtube,
        "discord": discord,
        "channels": channels,
        "setup": _setup(stored, youtube_from, google_from, channels)
        # The assistant sets up YouTube: it must not open by itself when that is off.
        | ({} if switch.network_on(conn, "youtube") else {"nothing_set_up": False}),
    }


def _guest_status(
    google_from: str | None,
    google_error: str | None,
    youtube_from: str | None,
    discord: dict,
    channels: list[dict],
) -> dict:
    """The same shape, with nothing of the server's: no source, no ID, no address. The only
    errors shown come from the user's own connections."""
    return {
        "server": False,
        "google": {
            "state": "error" if google_error else ("ready" if google_from else "not_set_up"),
            "source": None,
            "error": google_error,
            "client_id": "",
            "secret_set": False,
            "redirect_uri": "",
        },
        "mailbox": {
            "state": "not_set_up",
            "source": None,
            "error": None,
            "user": "",
            "host": "",
            "port": DEFAULT_IMAP_PORT,
            "password_set": False,
            "stored_password": False,
        },
        "youtube": {
            "state": "ready" if youtube_from else "not_set_up",
            "source": None,
            "error": None,
            "key_set": False,
        },
        "discord": discord,
        "channels": channels,
        "setup": {"steps": [], "done": 0, "total": 0, "nothing_set_up": False, "minutes": 0},
    }


def summary_time(stored: dict[str, str]) -> str:
    """When the daily summary is sent, as HH:MM on the clock of this computer."""
    return stored.get("discord_time") or discord_api.DEFAULT_TIME


def _discord(
    conn: Connection,
    base: Settings,
    now: Settings,
    stored: dict[str, str],
    lost: set[str],
) -> dict:
    source = "env" if base.discord_webhook_url else ("app" if now.discord_webhook_url else None)
    run = discord_api.last_run(conn) if source else None
    error = run["message"] if run and run["finished_at"] and not run["ok"] else None
    if not source and "discord_webhook_url" in lost:
        error = LOST_MESSAGE
    if source == "env" and not discord_api.is_webhook(base.discord_webhook_url):
        error = "DISCORD_WEBHOOK_URL in .env is not a Discord webhook URL."
    return {
        "state": "error" if error else ("ready" if source else "not_set_up"),
        "source": source,
        "error": error,
        "time": summary_time(stored),
        "url_set": bool(now.discord_webhook_url),
        "last_sent_at": run["finished_at"] if run and run["ok"] else None,
    }


def channel_states(conn: Connection) -> list[dict]:
    """Each active channel with a known YouTube account: is it connected to Google?"""
    states: dict[int, dict] = {}
    for row in conn.execute(
        "SELECT channels.id, channels.name, g.account_id AS linked, g.needs_reconnect "
        "FROM channels JOIN accounts ON accounts.channel_id = channels.id "
        "AND accounts.platform = 'youtube' AND accounts.platform_id IS NOT NULL "
        "AND accounts.archived_at IS NULL "
        "LEFT JOIN google_connections g ON g.account_id = accounts.id "
        "WHERE channels.user_id = viewflare_user_id() AND channels.archived_at IS NULL "
        "ORDER BY channels.created_at, channels.id, accounts.id"
    ):
        states.setdefault(
            row["id"],
            {
                "id": row["id"],
                "name": row["name"],
                "connected": row["linked"] is not None and not row["needs_reconnect"],
                "needs_reconnect": bool(row["needs_reconnect"]),
            },
        )
    return list(states.values())


def _setup(
    stored: dict[str, str],
    youtube_from: str | None,
    google_from: str | None,
    channels: list[dict],
) -> dict:
    """Progress of the setup assistant. Step 1 cannot be seen by the app, so the user says it
    is done; a working key or client proves it as well."""
    steps = [
        {"id": "apis", "done": bool(stored.get(APIS_FLAG) or youtube_from or google_from)},
        {"id": "youtube", "done": bool(youtube_from)},
        {"id": "google", "done": bool(google_from)},
        # Every channel needs its own sign-in once the Google client is ready.
        {
            "id": "channels",
            "done": bool(google_from and channels and all(c["connected"] for c in channels)),
        },
    ]
    return {
        "steps": steps,
        "done": sum(step["done"] for step in steps),
        "total": len(steps),
        "nothing_set_up": not any(step["done"] for step in steps),
        "minutes": 8,
    }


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


def clean_api_key(key: str) -> str:
    key = key.strip()
    if (
        not key
        or len(key) > MAX_VALUE_CHARS
        or not key.isascii()
        or not key.isprintable()
        or any(char.isspace() for char in key)
    ):
        raise SetupError("Paste the whole key, without spaces.")
    return key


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


def password_to_try(
    conn: Connection, settings: Settings, typed: str, host: str, port: int, user: str
) -> str:
    """The mailbox password typed in the form, or else the saved one. Empty when there is none."""
    stored = read_stored(conn, settings)
    # A saved password is only reused for the server and account it was saved for.
    same_target = (
        stored.get("imap_host"),
        stored.get("imap_port"),
        stored.get("imap_user"),
    ) == (host, str(port), user)
    return typed or (stored.get("imap_password", "") if same_target else "")
