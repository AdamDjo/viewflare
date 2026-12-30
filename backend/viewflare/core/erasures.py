"""The trace of what was erased, for the owner of the install. It holds no personal data."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from viewflare.core.db import Connection

KEPT_FOR = timedelta(days=90)


def record(conn: Connection, kind: str, outcome: str, now: datetime | None = None) -> None:
    conn.execute(
        "INSERT INTO erasure_log (kind, outcome, happened_at) VALUES (%s, %s, %s)",
        (kind, outcome, (now or datetime.now(UTC)).replace(microsecond=0)),
    )


def recent(conn: Connection, limit: int = 10) -> list[dict]:
    """The latest ones, newest first. Only the owner and the server see any."""
    rows = conn.execute(
        "SELECT kind, outcome, happened_at FROM erasure_log ORDER BY happened_at DESC, id DESC "
        "LIMIT %s",
        (limit,),
    )
    return [dict(row) for row in rows]


def prune(conn: Connection, now: datetime) -> None:
    conn.execute("DELETE FROM erasure_log WHERE happened_at < %s", (now - KEPT_FOR,))
