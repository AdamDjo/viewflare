"""Erasing a person: on their request at once, and a removed guest 7 days later.

One transaction writes down what to revoke at the networks and deletes the data: everything a
person has hangs from their `users` row. Revoking is tried afterwards, so a network that is
down never keeps the data here.

The owner's row is the exception: the server needs an owner. Everything of theirs is erased,
with their Google identity and the mailbox saved in the app, and the empty place is left to
the next sign-in with VIEWFLARE_OWNER_EMAIL. The server's Google client and YouTube key stay,
so guests carry on.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from psycopg import errors

from viewflare.accounts.users import LOCAL_OWNER_EMAIL
from viewflare.channels import connections, revocations, tiktok
from viewflare.core import erasures
from viewflare.core.config import Settings
from viewflare.core.db import SYSTEM, Connection, open_db, transaction

GUEST_KEPT_FOR = timedelta(days=7)
# The personal tables no other personal table owns: the rest follows them.
OWNED_ROOTS = (
    "channels",
    "accounts",
    "job_runs",
    "update_turns",
    "user_api_usage",
    "app_settings",
    "google_oauth_states",
    "tiktok_oauth_states",
)
# A background write of the same person can cross the deletion: it is simply done again.
ATTEMPTS = 3

log = logging.getLogger(__name__)


def erase_account(conn: Connection, settings: Settings) -> None:
    """Erase the person this connection works for, then ask the networks to forget them."""
    for attempt in range(ATTEMPTS):
        try:
            with transaction(conn):
                owner = conn.execute(
                    "SELECT is_superuser FROM users WHERE id = viewflare_user_id() FOR UPDATE"
                ).fetchone()
                if owner is None:
                    return  # erased by another request
                pending = _queue_revocations(conn, settings)
                if owner["is_superuser"]:
                    _empty_owner(conn)
                else:
                    conn.execute("DELETE FROM users WHERE id = viewflare_user_id()")
                erasures.record(conn, "account", "erased")
            break
        except (errors.DeadlockDetected, errors.SerializationFailure):
            if attempt == ATTEMPTS - 1:
                raise
    revocations.attempt(conn, settings, pending)


def erase_removed_guests(settings: Settings, now: datetime | None = None) -> None:
    """Erase the guests the owner removed 7 days ago or more."""
    now = now or datetime.now(UTC)
    due = "SELECT id FROM users WHERE NOT is_active AND NOT is_superuser AND removed_at <= %s"
    with open_db(settings.database_url, SYSTEM) as conn:
        guests = [row["id"] for row in conn.execute(due, (now - GUEST_KEPT_FOR,))]
    for guest in guests:
        try:
            _erase_guest(settings, guest, due, now)
        except Exception as exc:  # one must not stop the others; tried again at the next tick
            log.error("A removed guest could not be erased (%s)", type(exc).__name__)


def _erase_guest(settings: Settings, guest: int, due: str, now: datetime) -> None:
    with open_db(settings.database_url, guest) as conn:
        with transaction(conn):
            # Asked again under a lock: a new invitation may just have brought them back.
            still = conn.execute(
                f"{due} AND id = viewflare_user_id() FOR UPDATE", (now - GUEST_KEPT_FOR,)
            ).fetchone()
            if still is None:
                return
            pending = _queue_revocations(conn, settings)
            conn.execute("DELETE FROM users WHERE id = viewflare_user_id()")
            erasures.record(conn, "guest", "erased", now)
        revocations.attempt(conn, settings, pending)


def _queue_revocations(conn: Connection, settings: Settings) -> list[str]:
    if not settings.secret_key:
        return []
    pending = [
        revocations.queue(
            conn, settings.secret_key, "youtube", row["platform_id"], row["refresh_token"]
        )
        for row in conn.execute(
            "SELECT a.platform_id, c.refresh_token FROM google_connections c "
            "JOIN accounts a ON a.id = c.account_id WHERE c.user_id = viewflare_user_id() "
            "FOR UPDATE OF c"
        ).fetchall()
    ]
    pending += [
        tiktok.queue_revocation(conn, settings.secret_key, row)
        for row in conn.execute(
            "SELECT open_id, access_token, refresh_token, access_expires_at "
            "FROM tiktok_connections WHERE user_id = viewflare_user_id() FOR UPDATE"
        ).fetchall()
    ]
    return pending


def _empty_owner(conn: Connection) -> None:
    for table in OWNED_ROOTS:
        conn.execute(f"DELETE FROM {table} WHERE user_id = viewflare_user_id()")
    conn.execute(
        "DELETE FROM server_settings WHERE key = ANY(%s)",
        (list(connections.IMAP_KEYS),),
    )
    for table, column in (
        ("sessions", "user_id"),
        ("oauth_accounts", "user_id"),
        ("invitations", "created_by"),
    ):
        conn.execute(f"DELETE FROM {table} WHERE {column} = viewflare_user_id()")
    conn.execute(
        "UPDATE users SET email = %s, name = NULL, news_opt_in = false, news_choice_at = NULL "
        "WHERE id = viewflare_user_id()",
        (LOCAL_OWNER_EMAIL,),
    )
