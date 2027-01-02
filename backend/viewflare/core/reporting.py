"""A shared limit and backoff for calls to this server's YouTube Reporting project."""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta

from viewflare.core.db import Connection, transaction

WINDOW = timedelta(minutes=1)
CALLS_PER_WINDOW = 20
MAX_BACKOFF = timedelta(minutes=30)
_connection: ContextVar[Connection | None] = ContextVar("reporting_connection", default=None)


class Deferred(Exception):
    def __init__(self, until: datetime):
        self.until = until


@contextmanager
def shared_budget(conn: Connection) -> Iterator[None]:
    token = _connection.set(conn)
    try:
        yield
    finally:
        _connection.reset(token)


def reserve() -> None:
    conn = _connection.get()
    if conn is None:
        return
    now = datetime.now(UTC)
    with transaction(conn):
        conn.execute(
            "INSERT INTO reporting_usage (window_at, requests) VALUES (%s, 0) "
            "ON CONFLICT DO NOTHING",
            (now,),
        )
        row = conn.execute("SELECT * FROM reporting_usage FOR UPDATE").fetchone()
        retry = datetime.fromisoformat(row["retry_at"]) if row["retry_at"] else None
        if retry and retry > now:
            raise Deferred(retry)
        window = datetime.fromisoformat(row["window_at"])
        if window + WINDOW <= now:
            conn.execute("UPDATE reporting_usage SET window_at = %s, requests = 1", (now,))
        elif row["requests"] >= CALLS_PER_WINDOW:
            raise Deferred(window + WINDOW)
        else:
            conn.execute("UPDATE reporting_usage SET requests = requests + 1")


def back_off() -> None:
    conn = _connection.get()
    if conn is None:
        return
    now = datetime.now(UTC)
    with transaction(conn):
        row = conn.execute("SELECT retry_at, failures FROM reporting_usage FOR UPDATE").fetchone()
        previous = datetime.fromisoformat(row["retry_at"]) if row["retry_at"] else None
        if previous and previous > now:
            raise Deferred(previous)
        failures = min(row["failures"] + 1, 6) if previous and now - previous < MAX_BACKOFF else 1
        until = now + min(WINDOW * 2 ** (failures - 1), MAX_BACKOFF)
        conn.execute("UPDATE reporting_usage SET retry_at = %s, failures = %s", (until, failures))
    raise Deferred(until)
