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
