"""SQLite database: connection and schema migrations.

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
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from viewflare import migrations as migrations_package

logger = logging.getLogger(__name__)

NAME_PATTERN = re.compile(r"^[0-9]{8}_[0-9]{4}_[a-z0-9_]+$")

# The migrations that were a numbered list before they became files. A database made by that
# code only stores a number N (`PRAGMA user_version`): it is carried over by recording the
# first N of these names as applied. Frozen: never add to it.
LEGACY_NAMES: tuple[str, ...] = (
    "0001_channels",
    "0002_youtube_details_handles",
    "0003_archive_account",
    "0004_videos_and_quota",
    "0005_video_length",
    "0006_history_and_trends",
    "0007_subscriber_count",
    "0008_channel_features",
    "0009_google_studio",
    "0010_comments_to_answer",
    "0011_unread_emails",
    "0012_change_log",
    "0013_app_settings",
    "0014_google_oauth_intent",
)


@dataclass(frozen=True)
class Migration:
    name: str
    sql: str


def load_migrations() -> list[Migration]:
    """Every migration file, sorted by name. Works from the source tree and once installed."""
    found = []
    for module in pkgutil.iter_modules(migrations_package.__path__):
        if module.name not in LEGACY_NAMES and not NAME_PATTERN.match(module.name):
            raise RuntimeError(
                f"Migration file '{module.name}' is badly named: "
                "use <YYYYMMDD>_<HHMM>_<short_name>.py (see CONTRIBUTING.md)."
            )
        loaded = importlib.import_module(f"{migrations_package.__name__}.{module.name}")
        found.append(Migration(module.name, loaded.SQL))
    return sorted(found, key=lambda migration: migration.name)


MIGRATIONS: list[Migration] = load_migrations()


def connect(db_path: Path) -> sqlite3.Connection:
    """Open the database, creating its folder if needed."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def open_db(db_path: Path) -> Iterator[sqlite3.Connection]:
    """A connection to the database, closed when the block ends."""
    conn = connect(db_path)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Commit when the block succeeds, roll back when it raises. The connection stays open."""
    with conn:
        yield conn


def applied_names(conn: sqlite3.Connection) -> set[str]:
    return {row[0] for row in conn.execute("SELECT name FROM schema_migrations")}


def prepare_tracking(conn: sqlite3.Connection) -> None:
    """Create `schema_migrations`, carrying over a database made by the numbered migrations."""
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
    ).fetchone()
    if exists:
        return
    legacy_version = conn.execute("PRAGMA user_version").fetchone()[0]
    if legacy_version > len(LEGACY_NAMES):
        raise RuntimeError(
            f"Database schema version {legacy_version} is newer than this app. Update ViewFlare."
        )
    values = ", ".join(f"('{name}')" for name in LEGACY_NAMES[:legacy_version])
    carry_over = f"INSERT INTO schema_migrations (name) VALUES {values};" if values else ""
    try:
        # One transaction: either the table and the carried-over names exist, or neither does.
        # executescript commits first, so BEGIN is part of the script.
        conn.executescript(
            "BEGIN IMMEDIATE;"
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "    name       TEXT PRIMARY KEY,"
            "    applied_at TEXT NOT NULL DEFAULT (datetime('now'))"
            f");{carry_over}COMMIT;"
        )
    except sqlite3.Error:
        conn.rollback()
        # Another process may have done it first: not an error.
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
        ).fetchone():
            raise


def migrate(
    conn: sqlite3.Connection,
    migrations: list[Migration] | None = None,
    *,
    dev_mode: bool = False,
) -> list[str]:
    """Apply every migration the database has not run yet; return the names applied now.

    In dev mode, migrations recorded by another branch are only logged: one dev database can
    then follow several branches.
    """
    available = MIGRATIONS if migrations is None else migrations
    prepare_tracking(conn)
    known = {migration.name for migration in available}
    unknown = sorted(applied_names(conn) - known)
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
        if migration.name in applied_names(conn):
            continue
        # executescript commits first, so the record of the migration is in the same script.
        try:
            conn.executescript(
                f"BEGIN IMMEDIATE;\n{migration.sql}\n"
                f"INSERT INTO schema_migrations (name) VALUES ('{migration.name}');\nCOMMIT;"
            )
        except sqlite3.Error:
            conn.rollback()
            # Another process may have applied this migration first: not an error.
            if migration.name not in applied_names(conn):
                raise
        else:
            applied_now.append(migration.name)
    return applied_now


def init_db(db_path: Path, *, dev_mode: bool = False) -> None:
    """Create the database on first run and bring its schema up to date."""
    with open_db(db_path) as conn:
        # Write-ahead logging, remembered by the database file: pages keep reading while a
        # refresh writes.
        conn.execute("PRAGMA journal_mode = WAL")
        migrate(conn, dev_mode=dev_mode)
