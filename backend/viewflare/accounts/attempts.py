"""The limit on sign-in attempts, kept in the database: a restart or a second process does
not reset it."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from ipaddress import IPv6Address, ip_address, ip_network

from viewflare.core.db import Connection, lock, transaction

LIMIT = 20
WINDOW = timedelta(minutes=15)


def client_key(address: str) -> str:
    """What one client is counted as. An IPv6 user holds a whole /64 of addresses."""
    try:
        parsed = ip_address(address)
    except ValueError:
        return "unknown"
    if isinstance(parsed, IPv6Address):
        if parsed.ipv4_mapped:
            return str(parsed.ipv4_mapped)
        return str(ip_network((parsed, 64), strict=False))
    return str(parsed)


def prune(conn: Connection, now: datetime | None = None) -> None:
    """Erase the attempts that no longer count."""
    since = (now or datetime.now(UTC)) - WINDOW
    conn.execute("DELETE FROM sign_in_attempts WHERE attempted_at < %s", (since,))


def count(conn: Connection, client: str) -> bool:
    """Count one attempt of this client; False, and nothing counted, once over the limit."""
    with transaction(conn):
        lock(conn, f"viewflare.sign_in.{client}")
        prune(conn)
        made = conn.execute(
            "SELECT count(*) FROM sign_in_attempts WHERE client = %s", (client,)
        ).fetchone()[0]
        if made >= LIMIT:
            return False
        conn.execute("INSERT INTO sign_in_attempts (client) VALUES (%s)", (client,))
    return True
