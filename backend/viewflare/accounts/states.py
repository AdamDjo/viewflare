"""A sign-in with Google in progress.

Its `state` is single use and only accepted from the browser that started it, which holds a
second random value in a cookie. The invitation waits here during the trip to Google.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from viewflare.accounts.tokens import digest, new_token
from viewflare.core.db import Connection, transaction

MAX_AGE = timedelta(minutes=10)
# Rows are tiny and live ten minutes: high enough that others cannot push a sign-in out.
MAX_PENDING = 10_000


def create(conn: Connection, invitation: str | None) -> tuple[str, str, str]:
    """Remember a new sign-in; returns its state, the browser's value and the PKCE verifier."""
    state, browser, verifier = new_token(), new_token(), new_token() + new_token()
    with transaction(conn):
        conn.execute(
            "DELETE FROM sign_in_states WHERE created_at < %s", (datetime.now(UTC) - MAX_AGE,)
        )
        conn.execute(
            "DELETE FROM sign_in_states WHERE state_hash NOT IN "
            "(SELECT state_hash FROM sign_in_states ORDER BY created_at DESC LIMIT %s)",
            (MAX_PENDING - 1,),
        )
        conn.execute(
            "INSERT INTO sign_in_states (state_hash, browser_hash, code_verifier, "
            "invitation_hash) VALUES (%s, %s, %s, %s)",
            (digest(state), digest(browser), verifier, invitation and digest(invitation)),
        )
    return state, browser, verifier


def take(conn: Connection, state: str, browser: str) -> tuple[str, str | None] | None:
    """Use up a state: its PKCE verifier and invitation hash, or None when it is unknown,
    old, already used or started by another browser."""
    with transaction(conn):
        row = conn.execute(
            "DELETE FROM sign_in_states WHERE state_hash = %s AND browser_hash = %s "
            "AND created_at >= %s RETURNING code_verifier, invitation_hash",
            (digest(state), digest(browser), datetime.now(UTC) - MAX_AGE),
        ).fetchone()
    return None if row is None else (row["code_verifier"], row["invitation_hash"])
