"""The user's own Discord webhook: checking its address and posting one message to it.

The webhook URL holds a token: it is a secret. Nothing here logs it or puts it in a message.
The job name and the default time live here too, as Settings reads them without the job.
"""

from __future__ import annotations

import http.client
import json
import re
from collections.abc import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from viewflare import __version__
from viewflare.core import deadline
from viewflare.core.db import Connection

JOB = "discord"
DEFAULT_TIME = "08:00"
TIMEOUT_SECONDS = 15
# The only hosts a summary is ever sent to. The URL is rebuilt from these constants and the
# checked ID and token, never sent as typed.
HOSTS = {
    host: host
    for base in ("discord.com", "discordapp.com")
    for host in (base, f"ptb.{base}", f"canary.{base}")
}
WEBHOOK_PATH = re.compile(r"/api(?:/v\d+)?/webhooks/(\d{1,25})/([A-Za-z0-9_-]{1,100})")


class DiscordError(Exception):
    """The summary could not be sent. The message is safe to show: never the webhook URL."""


class SetupError(ValueError):
    """A value the user gave is not usable. The message is safe to show."""


def clean_webhook(url: str) -> str:
    """The webhook URL rebuilt from its checked parts: https, a Discord host, the ID and the
    token. Raises SetupError for anything else."""
    refused = SetupError(
        "Paste the webhook URL copied from Discord. It starts with "
        "https://discord.com/api/webhooks/."
    )
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        raise refused from None
    host = HOSTS.get((parts.hostname or "").lower())
    path = WEBHOOK_PATH.fullmatch(parts.path)
    if (
        parts.scheme != "https"
        or host is None
        or port is not None
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
        or path is None
    ):
        raise refused
    webhook_id, token = path.groups()
    # Checked again on the values themselves, right before they go into the address.
    if not re.fullmatch(r"\d{1,25}", webhook_id) or not re.fullmatch(
        r"[A-Za-z0-9_-]{1,100}", token
    ):
        raise refused
    return f"https://{host}/api/webhooks/{webhook_id}/{token}"


def is_webhook(url: str) -> bool:
    try:
        clean_webhook(url)
    except SetupError:
        return False
    return True


Opener = Callable[..., object]


def send(webhook_url: str, text: str, opener: Opener | None = None) -> None:
    """Post one message to the webhook. Raises DiscordError, never with the URL in it."""
    body = json.dumps(
        {
            "content": text,
            "username": "ViewFlare",
            # Titles are user text: never let them ping anyone.
            "allowed_mentions": {"parse": []},
        }
    ).encode()
    try:
        # Only Discord's own webhook addresses are ever called.
        request = Request(
            clean_webhook(webhook_url),
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "User-Agent": f"ViewFlare/{__version__} (+https://github.com/AdamDjo/viewflare)",
            },
        )
        deadline.check()
        with (opener or urlopen)(request, timeout=TIMEOUT_SECONDS):
            pass
    except HTTPError as exc:
        if exc.code in (401, 403, 404):
            raise DiscordError(
                "Discord does not know this webhook. Copy it again from Discord."
            ) from None
        if exc.code == 429:
            raise DiscordError("Discord asks to wait a moment. Try again later.") from None
        raise DiscordError(f"Discord refused the message (error {exc.code}).") from None
    except SetupError:
        raise DiscordError(
            "This is not a Discord webhook URL. Copy it again from Discord."
        ) from None
    except (URLError, OSError, ValueError, http.client.HTTPException):
        # The error text can quote the address: leave it out.
        raise DiscordError("Discord could not be reached.") from None


def last_run(conn: Connection) -> dict | None:
    row = conn.execute(
        "SELECT started_at, finished_at, ok, message FROM job_runs WHERE user_id = "
        "viewflare_user_id() AND job = %s",
        (JOB,),
    ).fetchone()
    if row is None:
        return None
    return dict(row) | {"ok": None if row["ok"] is None else bool(row["ok"])}


def forget_last_run(conn: Connection) -> None:
    """Drop the record of the last send and its error. Runs in the caller's transaction."""
    conn.execute("DELETE FROM job_runs WHERE user_id = viewflare_user_id() AND job = %s", (JOB,))
