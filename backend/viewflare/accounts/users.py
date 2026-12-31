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
    """Everyone the owner let in. A removed one stays listed, with `erased_at`, until their
    data is erased 7 days after the removal."""
    rows = conn.execute(
        "SELECT id, email, name, removed_at + interval '7 days' AS erased_at, "
        "max_channels AS channels, daily_units AS units FROM users "
        "WHERE NOT is_superuser AND (is_active OR removed_at IS NOT NULL) ORDER BY id"
    )
    return [dict(row) for row in rows]


def remove_guest(conn: Connection, user_id: int) -> bool:
    """Close a guest's account: no sign-in, no session, no background work. Their data is
    erased 7 days later (see accounts/erasure.py), unless a new invitation opens the account
    again before. False for anyone who is not a current guest."""
    with transaction(conn):
        closed = conn.execute(
            "UPDATE users SET is_active = false, removed_at = date_trunc('second', now()) "
            "WHERE id = %s AND is_active AND NOT is_superuser RETURNING id",
            (user_id,),
        ).fetchone()
        if closed is None:
            return False
        conn.execute("DELETE FROM sessions WHERE user_id = %s", (user_id,))
    return True


def account(conn: Connection) -> dict:
    """The choices of the person this connection works for."""
    row = conn.execute(
        "SELECT news_opt_in, news_choice_at FROM users WHERE id = viewflare_user_id()"
    ).fetchone()
    return {"on": bool(row["news_opt_in"]), "chosen_at": row["news_choice_at"]}


def choose_news(conn: Connection, on: bool) -> None:
    """Keep whether this person wants news by email, and when they said so. Nothing is sent."""
    with transaction(conn):
        conn.execute(
            "UPDATE users SET news_opt_in = %s, news_choice_at = date_trunc('second', now()) "
            "WHERE id = viewflare_user_id() AND news_opt_in IS DISTINCT FROM %s",
            (on, on),
        )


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
