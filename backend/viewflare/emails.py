"""Unread emails per channel alias.

One IMAP connection to the mailbox that receives every alias. Strictly read-only: the
mailbox is opened with EXAMINE (`readonly=True`) and headers are fetched with BODY.PEEK,
so nothing is ever marked as read. ViewFlare never sends, moves or deletes an email.

An email counts for an alias when the alias is one of its recipients in the To,
Delivered-To or X-Original-To headers (case-insensitive, exact address).
"""

from __future__ import annotations

import contextlib
import imaplib
import logging
import sqlite3
import ssl
from collections import Counter
from datetime import UTC, datetime, timedelta
from email.parser import BytesHeaderParser
from email.utils import getaddresses

from viewflare import features
from viewflare.config import Settings

FEATURE = "unread_emails"
JOB = "emails"
INTERVAL = timedelta(minutes=15)
TIMEOUT_SECONDS = 30
MAILBOX = "INBOX"
# Messages asked for in one FETCH, to keep the command short.
BATCH = 200
HEADERS = "(BODY.PEEK[HEADER.FIELDS (TO DELIVERED-TO X-ORIGINAL-TO)])"
RECIPIENT_HEADERS = ("To", "Delivered-To", "X-Original-To")

log = logging.getLogger(__name__)


class EmailError(Exception):
    """The mailbox could not be read. The message is safe to show: it never holds a secret."""


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def recipients(raw_headers: bytes) -> set[str]:
    """Lowercase addresses found in the recipient headers of one message."""
    message = BytesHeaderParser().parsebytes(raw_headers)
    values = [str(value) for name in RECIPIENT_HEADERS for value in message.get_all(name, [])]
    return {address.lower() for _, address in getaddresses(values) if address}


@contextlib.contextmanager
def _mailbox(host: str, port: int, user: str, password: str, client_class=None):
    """A signed-in connection with INBOX opened read-only (EXAMINE: flags cannot change).

    Raises EmailError, never with a secret in it. Always signs out.
    """
    client = None
    client_class = client_class or imaplib.IMAP4_SSL
    try:
        client = client_class(
            host, port, ssl_context=ssl.create_default_context(), timeout=TIMEOUT_SECONDS
        )
        client.login(user, password)
        status, _ = client.select(MAILBOX, readonly=True)
        if status != "OK":
            raise EmailError("The mailbox could not be opened.")
        yield client
    except EmailError:
        raise
    except imaplib.IMAP4.error as exc:
        # Server texts can repeat what was sent: keep them out of the message.
        raise EmailError("The mailbox refused the sign-in or the request.") from exc
    except UnicodeError:
        # imaplib encodes the login in ASCII; its error text would quote part of the password.
        raise EmailError(
            "The mailbox sign-in contains characters the server cannot accept."
        ) from None
    except (OSError, ssl.SSLError) as exc:
        raise EmailError("The mailbox server could not be reached.") from exc
    finally:
        if client is not None:
            with contextlib.suppress(imaplib.IMAP4.error, OSError):
                client.logout()


def check_mailbox(host: str, port: int, user: str, password: str, client_class=None) -> None:
    """Sign in and open INBOX read-only, nothing more. Raises EmailError when it fails."""
    with _mailbox(host, port, user, password, client_class):
        pass


def count_unread(settings: Settings, aliases: set[str], client_class=None) -> Counter:
    """Unread emails per alias (lowercase). Raises EmailError, never with a secret in it."""
    counts: Counter = Counter()
    with _mailbox(
        settings.imap_host,
        settings.imap_port,
        settings.imap_user,
        settings.imap_password,
        client_class,
    ) as client:
        status, found = client.uid("SEARCH", None, "UNSEEN", "UNDELETED")
        if status != "OK":
            raise EmailError("The mailbox could not be searched.")
        uids = (found[0] or b"").split()
        for start in range(0, len(uids), BATCH):
            batch = b",".join(uids[start : start + BATCH])
            status, parts = client.uid("FETCH", batch, HEADERS)
            if status != "OK":
                raise EmailError("The emails could not be read.")
            for part in parts:
                if isinstance(part, tuple):
                    counts.update(recipients(part[1]) & aliases)
    return counts


def sync_all(conn: sqlite3.Connection, settings: Settings, client_class=None) -> bool:
    """Count the unread emails of every active channel that has an alias and the feature on.

    False when nothing was needed (no mailbox set up, or no channel to look at); True after
    a read. Raises EmailError when the mailbox cannot be read; stored counts stay then.
    """
    if not settings.imap_configured:
        return False
    off = features.disabled_channels(conn, FEATURE)
    channels = {
        row["id"]: row["email_alias"].strip().lower()
        for row in conn.execute(
            "SELECT id, email_alias FROM channels "
            "WHERE archived_at IS NULL AND trim(coalesce(email_alias, '')) != ''"
        )
        if row["id"] not in off
    }
    with conn:  # a channel whose alias was removed must not keep showing an old count
        conn.execute(
            "UPDATE channels SET emails_unread = NULL, emails_checked_at = NULL "
            "WHERE trim(coalesce(email_alias, '')) = ''"
        )
    if not channels:
        return False
    counts = count_unread(settings, set(channels.values()), client_class)
    now = _iso(datetime.now(UTC))
    with conn:
        conn.executemany(
            "UPDATE channels SET emails_unread = ?, emails_checked_at = ? WHERE id = ?",
            [(counts[alias], now, channel_id) for channel_id, alias in channels.items()],
        )
    return True


def last_run(conn: sqlite3.Connection) -> dict | None:
    row = conn.execute(
        "SELECT started_at, finished_at, ok, message FROM job_runs WHERE job = ?", (JOB,)
    ).fetchone()
    return None if row is None else dict(row)


def is_due(conn: sqlite3.Connection, now: datetime | None = None) -> bool:
    now = now or datetime.now(UTC)
    run = last_run(conn)
    if run is None:
        return True
    started = datetime.fromisoformat(run["started_at"])
    # A start in the future means the clock was moved back: do not wait for it.
    return started + INTERVAL <= now or started > now + INTERVAL


def run_once(conn: sqlite3.Connection, settings: Settings) -> None:
    """Read the mailbox now and record the run like the other jobs. Silent when not set up."""
    if not settings.imap_configured:
        return
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO job_runs (job, started_at) VALUES (?, ?)",
            (JOB, _iso(datetime.now(UTC))),
        )
    try:
        read = sync_all(conn, settings)
        ok, message = True, "Counted the unread emails." if read else "No channel email to check."
    except EmailError as exc:
        ok, message = False, str(exc)
    except Exception as exc:  # the schedule must survive anything
        log.exception("Unread email check failed")
        ok, message = False, f"Unexpected error ({type(exc).__name__}). See the ViewFlare logs."
    with conn:
        conn.execute(
            "UPDATE job_runs SET finished_at = ?, ok = ?, message = ? WHERE job = ?",
            (_iso(datetime.now(UTC)), ok, message, JOB),
        )
