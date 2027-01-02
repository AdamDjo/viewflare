"""The person behind a request, and the owner of the install."""

from __future__ import annotations

from dataclasses import dataclass

from viewflare.core.db import Connection, transaction

# The address of the owner who never signed in: local mode needs none.
LOCAL_OWNER_EMAIL = "owner@localhost"


@dataclass(frozen=True)
class CurrentUser:
    id: int
    email: str
    name: str | None
    is_owner: bool


def guests(conn: Connection) -> list[dict]:
    """The people the owner let in and has not removed."""
    rows = conn.execute(
        "SELECT id, email, name FROM users WHERE is_active AND NOT is_superuser ORDER BY id"
    )
    return [dict(row) for row in rows]


def remove_guest(conn: Connection, user_id: int) -> bool:
    """Close a guest's account: no sign-in, no session, no background work. Their data stays,
    and a new invitation opens it again. False for anyone who is not a current guest."""
    with transaction(conn):
        closed = conn.execute(
            "UPDATE users SET is_active = false "
            "WHERE id = %s AND is_active AND NOT is_superuser RETURNING id",
            (user_id,),
        ).fetchone()
        if closed is None:
            return False
        conn.execute("DELETE FROM sessions WHERE user_id = %s", (user_id,))
    return True


def owner(conn: Connection) -> CurrentUser:
    """The owner, created the first time. Local mode acts as this user; in accounts mode it
    becomes the account of whoever signs in with the owner's address."""
    query = "SELECT id, email, name FROM users WHERE is_superuser"
    row = conn.execute(query).fetchone()
    if row is None:
        with transaction(conn):
            conn.execute(
                "INSERT INTO users (email, hashed_password, is_superuser, is_verified) "
                "VALUES (%s, '!', true, true) ON CONFLICT DO NOTHING",
                (LOCAL_OWNER_EMAIL,),
            )
        row = conn.execute(query).fetchone()
    return CurrentUser(row["id"], row["email"], row["name"], True)
