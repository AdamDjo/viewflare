"""Invitations: the only way to a new account, besides the owner's address."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from viewflare.accounts.tokens import digest, new_token
from viewflare.core.db import Connection, transaction

LIFETIME = timedelta(days=7)


def create(conn: Connection, owner_id: int) -> dict:
    """A new single-use invitation. Its token is returned here and never again."""
    token = new_token()
    with transaction(conn):
        row = conn.execute(
            "INSERT INTO invitations (token_hash, created_by, expires_at) VALUES (%s, %s, %s) "
            "RETURNING id, expires_at",
            (digest(token), owner_id, datetime.now(UTC) + LIFETIME),
        ).fetchone()
    return {"id": row["id"], "expires_at": row["expires_at"], "token": token}


def pending(conn: Connection) -> list[dict]:
    """The invitations that can still be used."""
    rows = conn.execute(
        "SELECT id, created_at, expires_at FROM invitations "
        "WHERE used_at IS NULL AND revoked_at IS NULL AND expires_at > now() "
        "ORDER BY created_at DESC, id DESC"
    )
    return [dict(row) for row in rows]


def revoke(conn: Connection, invitation_id: int) -> bool:
    with transaction(conn):
        return bool(
            conn.execute(
                "UPDATE invitations SET revoked_at = now() WHERE id = %s "
                "AND used_at IS NULL AND revoked_at IS NULL RETURNING id",
                (invitation_id,),
            ).fetchone()
        )
