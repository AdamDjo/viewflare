"""SQLite database: connection and schema migrations.

The schema version is stored in `PRAGMA user_version`. Each entry of MIGRATIONS moves the
database one version up. Never edit a migration that has shipped: add a new one.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

MIGRATIONS: list[str] = [
    # 1: channels and the platform accounts linked to them.
    # Accounts are identified by (platform, platform_id), never by name, so renaming a
    # channel or moving an account to another channel keeps its history.
    """
    CREATE TABLE channels (
        id          INTEGER PRIMARY KEY,
        name        TEXT NOT NULL,
        email_alias TEXT,
        archived_at TEXT,
        created_at  TEXT NOT NULL DEFAULT (datetime('now'))
    );

    CREATE TABLE accounts (
        id          INTEGER PRIMARY KEY,
        channel_id  INTEGER REFERENCES channels (id) ON DELETE SET NULL,
        platform    TEXT NOT NULL CHECK (platform IN ('youtube', 'tiktok', 'instagram')),
        platform_id TEXT NOT NULL,
        url         TEXT,
        created_at  TEXT NOT NULL DEFAULT (datetime('now')),
        UNIQUE (platform, platform_id)
    );

    CREATE INDEX accounts_channel_id ON accounts (channel_id);
    """,
    # 2: channel details fetched from YouTube, and accounts known only by their @handle.
    # TikTok and Instagram accounts are stored from their link before those platforms are
    # connected: platform_id stays NULL until the platform's API gives it.
    """
    ALTER TABLE channels ADD COLUMN description TEXT;
    ALTER TABLE channels ADD COLUMN avatar_url TEXT;
    ALTER TABLE channels ADD COLUMN banner_url TEXT;

    CREATE TABLE accounts_v2 (
        id          INTEGER PRIMARY KEY,
        channel_id  INTEGER REFERENCES channels (id) ON DELETE SET NULL,
        platform    TEXT NOT NULL CHECK (platform IN ('youtube', 'tiktok', 'instagram')),
        platform_id TEXT,
        handle      TEXT,
        url         TEXT,
        created_at  TEXT NOT NULL DEFAULT (datetime('now')),
        UNIQUE (platform, platform_id),
        CHECK (platform_id IS NOT NULL OR handle IS NOT NULL)
    );
    INSERT INTO accounts_v2 (id, channel_id, platform, platform_id, url, created_at)
        SELECT id, channel_id, platform, platform_id, url, created_at FROM accounts;
    DROP TABLE accounts;
    ALTER TABLE accounts_v2 RENAME TO accounts;

    CREATE INDEX accounts_channel_id ON accounts (channel_id);
    -- One pending account per handle; once connected, the platform ID is what counts.
    CREATE UNIQUE INDEX accounts_pending_handle ON accounts (platform, handle)
        WHERE platform_id IS NULL;
    """,
    # 3: archive an account on its own. An archived account keeps its channel and its
    # history; it is only hidden from the dashboard until it is restored.
    """
    ALTER TABLE accounts ADD COLUMN archived_at TEXT;
    """,
]

SCHEMA_VERSION = len(MIGRATIONS)


def connect(db_path: Path) -> sqlite3.Connection:
    """Open the database, creating its folder if needed."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def schema_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def migrate(conn: sqlite3.Connection) -> int:
    """Apply every pending migration and return the new schema version."""
    current = schema_version(conn)
    if current > SCHEMA_VERSION:
        raise RuntimeError(
            f"Database schema version {current} is newer than this app ({SCHEMA_VERSION}). "
            "Update ViewFlare."
        )
    for version in range(current + 1, SCHEMA_VERSION + 1):
        # executescript commits first, so the version bump runs in the same script.
        try:
            conn.executescript(
                f"BEGIN IMMEDIATE;\n{MIGRATIONS[version - 1]}\n"
                f"PRAGMA user_version = {version};\nCOMMIT;"
            )
        except sqlite3.Error:
            conn.rollback()
            # Another process may have applied this migration first: not an error.
            if schema_version(conn) < version:
                raise
    return schema_version(conn)


def init_db(db_path: Path) -> None:
    """Create the database on first run and bring its schema up to date."""
    conn = connect(db_path)
    try:
        migrate(conn)
    finally:
        conn.close()
