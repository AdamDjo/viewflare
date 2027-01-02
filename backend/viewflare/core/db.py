"""PostgreSQL database: connection, transactions and schema migrations.

Every access goes through `open_db` and `transaction`. A connection is in autocommit mode, so a
read never leaves a transaction open: only a `transaction` block starts one.

A connection is opened for someone: the user whose rows it reads and writes (row level
security, and the `user_id = viewflare_user_id()` of the queries), or `SYSTEM`, which sees no
personal row at all.

Each migration is one file in `viewflare/migrations/`, named `<id>_<short_name>.py`, with an
`SQL` string. The database remembers which ones ran, by name, in `schema_migrations`; the
missing ones are applied in name order, each in its own transaction. Never edit a migration
that has shipped: add a new one. See CONTRIBUTING.md.
"""

from __future__ import annotations

import importlib
import logging
import pkgutil
import re
import time
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Final

import psycopg
from psycopg.adapt import Loader
from psycopg.pq import TransactionStatus
from psycopg.types.string import StrDumperUnknown, TextLoader

from viewflare import migrations as migrations_package
from viewflare.core import roles

logger = logging.getLogger(__name__)

NAME_PATTERN = re.compile(r"^[0-9]{8}_[0-9]{4}_[a-z0-9_]+$")
MIGRATION_LOCK = "viewflare.migrate"
CONNECT_TIMEOUT_SECONDS = 5


@dataclass(frozen=True)
class Migration:
    name: str
    sql: str


def load_migrations() -> list[Migration]:
    """Every migration file, sorted by name. Works from the source tree and once installed."""
    found = []
    for module in pkgutil.iter_modules(migrations_package.__path__):
        if not NAME_PATTERN.match(module.name):
            raise RuntimeError(
                f"Migration file '{module.name}' is badly named: "
                "use <YYYYMMDD>_<HHMM>_<short_name>.py (see CONTRIBUTING.md)."
            )
        loaded = importlib.import_module(f"{migrations_package.__name__}.{module.name}")
        found.append(Migration(module.name, loaded.SQL))
    return sorted(found, key=lambda migration: migration.name)


MIGRATIONS: list[Migration] = load_migrations()


class Row(tuple):
    """A result row, read by column name or by position. `dict(row)` gives its columns."""

    _index: dict[str, int]

    def __getitem__(self, key):
        return super().__getitem__(self._index[key] if isinstance(key, str) else key)

    def keys(self) -> list[str]:
        return list(self._index)


def _rows(cursor):
    index = {column.name: position for position, column in enumerate(cursor.description or ())}

    def make(values: Sequence) -> Row:
        row = Row(values)
        row._index = index
        return row

    return make


class _MomentLoader(Loader):
    """A `timestamptz` as the app writes and serves moments: 2026-12-05T10:00:00Z."""

    def load(self, data) -> str:
        # The session runs in UTC, so PostgreSQL sends "2026-12-05 10:00:00+00".
        return bytes(data).decode().removesuffix("+00").replace(" ", "T") + "Z"


class _TextDumper(StrDumperUnknown):
    """PostgreSQL text cannot hold the NUL character, which a comment or a title sent by a
    platform may contain: it is left out, so that one of them never stops a sync."""

    def dump(self, obj: str):
        return super().dump(obj.replace("\x00", ""))


class _NumberLoader(Loader):
    """`numeric`, the type of a sum of `bigint`: an int or a float, never a Decimal."""

    def load(self, data) -> int | float:
        text = bytes(data).decode()
        return int(text) if text.lstrip("-").isdigit() else float(text)


class _System:
    """No user: for the work on the tables that hold nobody's data."""


SYSTEM: Final = _System()
User = int | _System


class Connection(psycopg.Connection):
    """A psycopg connection with the two shortcuts the app uses."""

    # The user it was opened for, as `open_db` set it; None for SYSTEM.
    user_id: int | None = None

    def executemany(self, query: str, params: Iterable[Sequence]) -> None:
        with self.cursor() as cursor:
            cursor.executemany(query, params)

    @property
    def in_transaction(self) -> bool:
        return self.info.transaction_status != TransactionStatus.IDLE


def connect(database_url: str) -> Connection:
    """Open the database."""
    conn = Connection.connect(
        database_url,
        autocommit=True,
        row_factory=_rows,
        connect_timeout=CONNECT_TIMEOUT_SECONDS,
        options="-c TimeZone=UTC -c DateStyle=ISO",
    )
    conn.adapters.register_dumper(str, _TextDumper)
    conn.adapters.register_loader("timestamptz", _MomentLoader)
    conn.adapters.register_loader("numeric", _NumberLoader)
    # JSON is read back as text: the code that wrote it parses it.
    conn.adapters.register_loader("jsonb", TextLoader)
    return conn


def act_for(conn: Connection, user: User) -> None:
    """Set who the connection works for, replacing whoever used it before."""
    if user is not SYSTEM and type(user) is not int:
        raise TypeError("Open the database for a user's ID, or for SYSTEM.")
    conn.user_id = None if user is SYSTEM else user
    conn.execute(
        "SELECT set_config('viewflare.user_id', %s, false)",
        ("" if conn.user_id is None else str(conn.user_id),),
    )


def another_user_has(conn: Connection, query: str, params: tuple = ()) -> bool:
    """Whether `query` finds a row for any other user. Only the yes or no comes out: for what
    a platform shares between them, such as one sign-in. Call it outside a transaction."""
    mine = conn.user_id
    others = conn.execute("SELECT id FROM users WHERE id IS DISTINCT FROM %s", (mine,)).fetchall()
    try:
        for row in others:
            act_for(conn, row[0])
            if conn.execute(query, params or None).fetchone():
                return True
        return False
    finally:
        act_for(conn, SYSTEM if mine is None else mine)


@contextmanager
def open_db(database_url: str, user: User) -> Iterator[Connection]:
    """A connection to the database for this user (or SYSTEM), closed when the block ends."""
    conn = connect(database_url)
    try:
        act_for(conn, user)
        yield conn
    finally:
        conn.close()


@contextmanager
def transaction(conn: Connection) -> Iterator[Connection]:
    """Commit when the block succeeds, roll back when it raises. The connection stays open.

    Inside another transaction, it is a savepoint of that one.
    """
    with conn.transaction():
        yield conn


@contextmanager
def snapshot(conn: Connection) -> Iterator[Connection]:
    """A transaction whose reads all see the database as it was at the first one.

    Not to be nested in another transaction.
    """
    with transaction(conn):
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        yield conn


def lock(conn: Connection, name: str) -> None:
    """Wait for, then hold until the end of the transaction, the lock of this name.

    Two writers that would read then replace the same rows take it first, one after the other.
    """
    if not conn.in_transaction:
        raise RuntimeError("A lock is only held inside a transaction.")
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (name,))


@contextmanager
def try_lock(conn: Connection, name: str, wait: float = 0) -> Iterator[bool]:
    """Hold the lock of this name for the block, and say whether it could be taken, trying
    for `wait` seconds.

    No transaction stays open: the lock belongs to the connection, so PostgreSQL releases it
    when the process dies. The same connection may take it again.
    """
    query = "SELECT pg_try_advisory_lock(hashtextextended(%s, 0))"
    until = time.monotonic() + wait
    while not (taken := conn.execute(query, (name,)).fetchone()[0]) and time.monotonic() < until:
        time.sleep(0.1)
    try:
        yield taken
    finally:
        if taken and not conn.closed and not conn.broken:
            conn.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (name,))


def update_lock(conn: Connection, wait: float = 0):
    """The lock of this user's update: whoever fetches their figures holds it, the worker,
    the Refresh button and the first sync after a connection alike."""
    return try_lock(conn, f"viewflare.update.{conn.user_id}", wait)


def applied_names(conn: Connection) -> set[str]:
    return {row[0] for row in conn.execute("SELECT name FROM schema_migrations")}


def migrate(
    conn: Connection,
    migrations: list[Migration] | None = None,
    *,
    dev_mode: bool = False,
) -> list[str]:
    """Apply every migration the database has not run yet; return the names applied now.

    Processes that start together wait for each other. In dev mode, migrations recorded by
    another branch are only logged: one dev database can then follow several branches.
    """
    available = MIGRATIONS if migrations is None else migrations
    conn.execute("SELECT pg_advisory_lock(hashtextextended(%s, 0))", (MIGRATION_LOCK,))
    try:
        return _apply(conn, available, dev_mode)
    finally:
        conn.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (MIGRATION_LOCK,))


def _apply(conn: Connection, available: list[Migration], dev_mode: bool) -> list[str]:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        '    name       text COLLATE "C" PRIMARY KEY,'
        "    applied_at timestamptz NOT NULL DEFAULT date_trunc('second', now())"
        ")"
    )
    applied = applied_names(conn)
    unknown = sorted(applied - {migration.name for migration in available})
    if unknown and dev_mode:
        logger.warning(
            "Dev mode: the database has migrations this branch does not know: %s",
            ", ".join(unknown),
        )
    elif unknown:
        raise RuntimeError(
            "The database was made by a newer ViewFlare "
            f"(unknown migrations: {', '.join(unknown)}). Update ViewFlare."
        )
    applied_now = []
    for migration in available:
        if migration.name in applied:
            continue
        with transaction(conn):
            conn.execute(migration.sql)
            conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (migration.name,))
        applied_now.append(migration.name)
    return applied_now


def init_db(database_url: str, *, dev_mode: bool = False, app_password: str | None = None) -> None:
    """Create the schema on first run and bring it up to date, as its owner. With
    `app_password`, also set up the login the app runs as (see roles.py)."""
    conn = connect(database_url)
    try:
        conn.execute("SELECT pg_advisory_lock(hashtextextended(%s, 0))", (MIGRATION_LOCK,))
        try:
            migrate(conn, dev_mode=dev_mode)
            if app_password is not None:
                roles.ensure_app_role(conn, app_password)
        finally:
            conn.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (MIGRATION_LOCK,))
    finally:
        conn.close()
