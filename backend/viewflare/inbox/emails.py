"""Unread emails per channel alias: counts for every page, and the newest ones for the Inbox.

One IMAP connection to the mailbox that receives every alias. Strictly read-only: the
mailbox is opened with EXAMINE (`readonly=True`) and headers are fetched with BODY.PEEK,
so nothing is ever marked as read. ViewFlare never sends, moves or deletes an email.

An email counts for an alias when the alias is one of its recipients in the To,
Delivered-To or X-Original-To headers (case-insensitive, exact address).

Sender, subject and date are read when the Inbox is opened and kept in memory for a moment,
never in the database. Bodies are never fetched. Header text comes from strangers: it is
decoded defensively, shown as plain text, and never logged.
"""

from __future__ import annotations

import contextlib
import imaplib
import logging
import re
import ssl
import threading
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from email.errors import HeaderParseError
from email.header import decode_header
from email.parser import BytesHeaderParser, HeaderParser
from email.utils import getaddresses, parsedate_to_datetime

from viewflare.core import deadline, features, switch
from viewflare.core.config import Settings
from viewflare.core.db import Connection, transaction

FEATURE = "unread_emails"
JOB = "emails"
INTERVAL = timedelta(minutes=15)
TIMEOUT_SECONDS = 30
MAILBOX = "INBOX"
# Messages asked for in one FETCH, to keep the command short.
BATCH = 200
HEADERS = "(BODY.PEEK[HEADER.FIELDS (TO DELIVERED-TO X-ORIGINAL-TO)])"
RECIPIENT_HEADERS = ("To", "Delivered-To", "X-Original-To")
SUMMARY_HEADERS = "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE TO DELIVERED-TO X-ORIGINAL-TO)])"
# The newest unread emails listed per address; the count stays exact beyond it.
LIST_LIMIT = 50
# How long one read of the mailbox answers the Inbox, so reloads do not sign in every time.
CACHE_SECONDS = 60
TEXT_LIMIT = 300
# Control characters, and the marks that reorder text to disguise it.
_UNSAFE = re.compile(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ud800-\udfff]+")
_UID = re.compile(rb"\bUID (\d+)")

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
    deadline.check()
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


def _decoded(value: str) -> str:
    """One header value as readable text: encoded words undone, unsafe characters removed."""
    try:
        text = "".join(
            chunk if isinstance(chunk, str) else _text(chunk, charset)
            for chunk, charset in decode_header(value)
        )
    except (HeaderParseError, ValueError):
        text = value  # a broken encoded word is shown as written
    return " ".join(_UNSAFE.sub(" ", text).split())[:TEXT_LIMIT]


def _text(chunk: bytes, charset: str | None) -> str:
    try:
        return chunk.decode(charset or "raw-unicode-escape", "replace")
    except (LookupError, ValueError):  # a charset nobody knows
        return chunk.decode("utf-8", "replace")


def summary(raw_headers: bytes) -> dict:
    """Sender, subject and date of one message. A part that cannot be read is empty or None."""
    # Raw 8-bit headers are read as UTF-8; encoded words are decoded afterwards.
    message = HeaderParser().parsestr(raw_headers.decode("utf-8", "replace"))
    name, address = "", ""
    with contextlib.suppress(ValueError, TypeError, IndexError):
        name, address = getaddresses([str(message.get("From", ""))])[0]
    date = None
    with contextlib.suppress(ValueError, TypeError, IndexError, OverflowError):
        sent = parsedate_to_datetime(str(message.get("Date", "")))
        if sent.tzinfo is None:
            sent = sent.replace(tzinfo=UTC)
        date = _iso(sent.astimezone(UTC))
    return {
        "sender": _decoded(name) or _decoded(address),
        "subject": _decoded(str(message.get("Subject", ""))),
        "date": date,
    }


def _unread_uids(client) -> list[bytes]:
    status, found = client.uid("SEARCH", None, "UNSEEN", "UNDELETED")
    if status != "OK":
        raise EmailError("The mailbox could not be searched.")
    return (found[0] or b"").split()


def _fetch(client, uids: list[bytes], items: str):
    """(uid, header block) of each message, a batch at a time."""
    for start in range(0, len(uids), BATCH):
        status, parts = client.uid("FETCH", b",".join(uids[start : start + BATCH]), items)
        if status != "OK":
            raise EmailError("The emails could not be read.")
        for index, part in enumerate(parts):
            if isinstance(part, tuple):
                # Servers put the UID before the headers or after them.
                after = parts[index + 1] if index + 1 < len(parts) else b""
                uid = _UID.search(part[0]) or (
                    _UID.search(after) if isinstance(after, bytes) else None
                )
                yield (uid[1] if uid else None), part[1]


def _matches(client, aliases: set[str]) -> dict[str, list[bytes | None]]:
    """The unread messages of each alias, oldest first."""
    found: dict[str, list[bytes | None]] = {alias: [] for alias in aliases}
    for uid, headers in _fetch(client, _unread_uids(client), HEADERS):
        for alias in recipients(headers) & aliases:
            found[alias].append(uid)
    return found


def _sign_in(settings: Settings, client_class=None):
    return _mailbox(
        settings.imap_host,
        settings.imap_port,
        settings.imap_user,
        settings.imap_password,
        client_class,
    )


def count_unread(settings: Settings, aliases: set[str], client_class=None) -> Counter:
    """Unread emails per alias (lowercase). Raises EmailError, never with a secret in it."""
    with _sign_in(settings, client_class) as client:
        return Counter({alias: len(uids) for alias, uids in _matches(client, aliases).items()})


def list_unread(
    settings: Settings, aliases: set[str], client_class=None
) -> tuple[Counter, dict[str, list[dict]]]:
    """Unread count per alias, and the summaries of its newest LIST_LIMIT messages."""
    with _sign_in(settings, client_class) as client:
        found = _matches(client, aliases)
        newest = {
            alias: sorted((u for u in uids if u), key=int)[-LIST_LIMIT:]
            for alias, uids in found.items()
        }
        wanted = sorted({uid for uids in newest.values() for uid in uids}, key=int)
        read = {uid: summary(raw) for uid, raw in _fetch(client, wanted, SUMMARY_HEADERS)}
    counts = Counter({alias: len(uids) for alias, uids in found.items()})
    return counts, {
        alias: [read[uid] for uid in reversed(uids) if uid in read]
        for alias, uids in newest.items()
    }


def _channels(conn: Connection) -> list[dict]:
    """Active channels, each with its alias (lowercase) and why its emails are not read."""
    off = features.disabled_channels(conn, FEATURE)
    channels = []
    for row in conn.execute(
        f"SELECT id, name, {switch.avatar_sql(conn)}, email_alias, emails_unread FROM channels "
        "WHERE user_id = viewflare_user_id() AND archived_at IS NULL ORDER BY created_at, id"
    ):
        alias = (row["email_alias"] or "").strip().lower()
        state = "off" if row["id"] in off else "ok" if alias else "no_address"
        channels.append({**dict(row), "alias": alias, "state": state})
    return channels


def _store_counts(conn: Connection, counts: Counter, channels: list[dict]) -> None:
    now = _iso(datetime.now(UTC))
    with transaction(conn):
        conn.executemany(
            "UPDATE channels SET emails_unread = %s, emails_checked_at = %s WHERE id = %s "
            "AND lower(trim(email_alias)) = %s",  # not if the address changed meanwhile
            [
                (counts[c["alias"]], now, c["id"], c["alias"])
                for c in channels
                if c["state"] == "ok"
            ],
        )


class Reader:
    """The last read of the mailbox, in memory only. One read at a time."""

    def __init__(self):
        self._lock = threading.Lock()
        self._key = None
        self._at = 0.0
        self._result = None

    def read(self, settings: Settings, aliases: set[str], client_class=None):
        """`(fresh, result)`; `result` is what `list_unread` returns, or the EmailError."""
        key = (
            settings.imap_host,
            settings.imap_port,
            settings.imap_user,
            settings.imap_password,
            frozenset(aliases),
        )
        with self._lock:
            if key == self._key and time.monotonic() - self._at < CACHE_SECONDS:
                return False, self._result
            try:
                result = list_unread(settings, aliases, client_class)
            except EmailError as exc:
                result = exc
            self._key, self._at, self._result = key, time.monotonic(), result
            return True, result


def inbox(conn: Connection, settings: Settings, reader: Reader, client_class=None) -> dict:
    """The unread emails of every active channel, newest first, and why some are missing."""
    channels = _channels(conn)
    aliases = {c["alias"] for c in channels if c["state"] == "ok"}
    state, error, counts, listed = "ok", None, None, {}
    if not settings.imap_configured:
        state = "not_set_up"
    elif aliases:
        fresh, result = reader.read(settings, aliases, client_class)
        if isinstance(result, EmailError):
            state, error = "error", str(result)
        else:
            counts, listed = result
            if fresh:  # the menu and Overview then say the same as this list
                _store_counts(conn, counts, channels)
    emails = [
        {"channel_id": c["id"], **message}
        for c in channels
        if c["state"] == "ok"
        for message in listed.get(c["alias"], [])
    ]
    emails.sort(key=lambda message: message["date"] or "", reverse=True)
    return {
        "state": state,
        "error": error,
        "channels": [
            {
                "id": c["id"],
                "name": c["name"],
                "avatar_url": c["avatar_url"],
                "state": c["state"],
                "unread": counts[c["alias"]] if counts is not None and c["state"] == "ok" else None,
            }
            for c in channels
        ],
        "emails": emails,
    }


def stored_unread(conn: Connection, settings: Settings) -> int | None:
    """Unread emails at the last read, over the channels that are counted; None if unknown."""
    if not settings.imap_configured:
        return None
    known = [
        c["emails_unread"]
        for c in _channels(conn)
        if c["state"] == "ok" and c["emails_unread"] is not None
    ]
    return sum(known) if known else None


def sync_all(conn: Connection, settings: Settings, client_class=None) -> bool:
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
            "WHERE user_id = viewflare_user_id() AND archived_at IS NULL "
            "AND trim(coalesce(email_alias, '')) != ''"
        )
        if row["id"] not in off
    }
    with transaction(conn):  # a channel whose alias was removed must not keep showing an old count
        conn.execute(
            "UPDATE channels SET emails_unread = NULL, emails_checked_at = NULL "
            "WHERE user_id = viewflare_user_id() AND trim(coalesce(email_alias, '')) = ''"
        )
    if not channels:
        return False
    counts = count_unread(settings, set(channels.values()), client_class)
    now = _iso(datetime.now(UTC))
    with transaction(conn):
        conn.executemany(
            "UPDATE channels SET emails_unread = %s, emails_checked_at = %s WHERE id = %s",
            [(counts[alias], now, channel_id) for channel_id, alias in channels.items()],
        )
    return True


def last_run(conn: Connection) -> dict | None:
    row = conn.execute(
        "SELECT started_at, finished_at, ok, message FROM job_runs WHERE user_id = "
        "viewflare_user_id() AND job = %s",
        (JOB,),
    ).fetchone()
    return None if row is None else dict(row)


def forget_last_run(conn: Connection) -> None:
    """Read the mailbox again soon, and drop an old error. Runs in the caller's transaction."""
    conn.execute("DELETE FROM job_runs WHERE user_id = viewflare_user_id() AND job = %s", (JOB,))


def is_due(conn: Connection, now: datetime | None = None) -> bool:
    now = now or datetime.now(UTC)
    run = last_run(conn)
    if run is None:
        return True
    started = datetime.fromisoformat(run["started_at"])
    # A start in the future means the clock was moved back: do not wait for it.
    return started + INTERVAL <= now or started > now + INTERVAL


def run_once(conn: Connection, settings: Settings) -> None:
    """Read the mailbox now and record the run like the other jobs. Silent when not set up."""
    if not settings.imap_configured:
        return
    with transaction(conn):
        conn.execute(
            "INSERT INTO job_runs (job, started_at) VALUES (%s, %s) "
            "ON CONFLICT (user_id, job) DO UPDATE SET started_at = excluded.started_at, "
            "finished_at = NULL, ok = NULL, message = NULL",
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
    with transaction(conn):
        conn.execute(
            "UPDATE job_runs SET finished_at = %s, ok = %s, message = %s WHERE user_id = "
            "viewflare_user_id() AND job = %s",
            (_iso(datetime.now(UTC)), ok, message, JOB),
        )
