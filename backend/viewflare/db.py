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
    # 4: public stats of every video, and the API quota spent each day.
    # Videos belong to an account, not a channel, so moving an account moves its videos.
    # Counts are NULL when the platform hides them (likes hidden, comments turned off).
    """
    ALTER TABLE accounts ADD COLUMN videos_synced_at TEXT;
    ALTER TABLE accounts ADD COLUMN videos_error TEXT;

    CREATE TABLE videos (
        id            INTEGER PRIMARY KEY,
        account_id    INTEGER NOT NULL REFERENCES accounts (id) ON DELETE CASCADE,
        platform_id   TEXT NOT NULL,
        title         TEXT NOT NULL,
        published_at  TEXT NOT NULL,
        thumbnail_url TEXT,
        views         INTEGER,
        likes         INTEGER,
        comments      INTEGER,
        synced_at     TEXT NOT NULL,
        UNIQUE (account_id, platform_id)
    );
    CREATE INDEX videos_account_published ON videos (account_id, published_at);

    -- Quota units spent per platform and per quota day (for YouTube, a Pacific time day).
    CREATE TABLE api_usage (
        platform TEXT NOT NULL,
        day      TEXT NOT NULL,
        units    INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (platform, day)
    );
    """,
    # 5: video length, to tell Shorts from long videos. NULL until the next refresh.
    """
    ALTER TABLE videos ADD COLUMN duration_seconds INTEGER;
    """,
    # 6: history of every video's counters, the figures computed from it, and the record of
    # the automatic refresh. A video that leaves its channel is first marked removed, so one
    # odd reply or a short spell as private does not erase its history.
    # Snapshot times are Unix seconds; the stats already stored become the first snapshot.
    """
    ALTER TABLE videos ADD COLUMN removed_at TEXT;
    ALTER TABLE videos ADD COLUMN views_24h INTEGER;
    ALTER TABLE videos ADD COLUMN rising INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE videos ADD COLUMN score REAL;
    ALTER TABLE videos ADD COLUMN score_peers INTEGER;

    CREATE TABLE video_snapshots (
        video_id INTEGER NOT NULL REFERENCES videos (id) ON DELETE CASCADE,
        taken_at INTEGER NOT NULL,
        views    INTEGER,
        likes    INTEGER,
        comments INTEGER,
        PRIMARY KEY (video_id, taken_at)
    ) WITHOUT ROWID;
    INSERT INTO video_snapshots (video_id, taken_at, views, likes, comments)
        SELECT id, CAST(strftime('%s', synced_at) AS INTEGER), views, likes, comments FROM videos;

    -- The latest run of each background job. `finished_at` is NULL while it runs.
    CREATE TABLE job_runs (
        job         TEXT PRIMARY KEY,
        started_at  TEXT NOT NULL,
        finished_at TEXT,
        ok          INTEGER,
        message     TEXT
    );
    """,
    # 7: the public subscriber count, read with each video refresh. NULL until then, or
    # when the creator hides it.
    """
    ALTER TABLE accounts ADD COLUMN subscribers INTEGER;
    """,
    # 8: features switched on or off per channel (see features.py). Only choices are stored;
    # a feature with no row is on. Linked by channel ID, so a rename or a move keeps them.
    """
    CREATE TABLE channel_features (
        channel_id INTEGER NOT NULL REFERENCES channels (id) ON DELETE CASCADE,
        feature    TEXT NOT NULL,
        enabled    INTEGER NOT NULL CHECK (enabled IN (0, 1)),
        PRIMARY KEY (channel_id, feature)
    ) WITHOUT ROWID;
    """,
    # 9: Google sign-in and Studio metrics. A connection belongs to a YouTube account, so a
    # move to another channel keeps it. Tokens are stored encrypted (see vault.py); a state
    # row lives only between the click on "Connect" and Google's reply. Daily reach rows
    # come from the YouTube Reporting API; the figures per video are computed from them.
    """
    CREATE TABLE google_connections (
        account_id        INTEGER PRIMARY KEY REFERENCES accounts (id) ON DELETE CASCADE,
        refresh_token     TEXT NOT NULL,
        access_token      TEXT,
        access_expires_at INTEGER,
        scope             TEXT NOT NULL,
        connected_at      TEXT NOT NULL DEFAULT (datetime('now')),
        needs_reconnect   INTEGER NOT NULL DEFAULT 0,
        studio_synced_at  TEXT,
        studio_error      TEXT,
        reporting_job_id  TEXT,
        reach_after       TEXT
    );

    CREATE TABLE google_oauth_states (
        state         TEXT PRIMARY KEY,
        account_id    INTEGER NOT NULL REFERENCES accounts (id) ON DELETE CASCADE,
        code_verifier TEXT NOT NULL,
        created_at    INTEGER NOT NULL
    );

    CREATE TABLE video_reach_days (
        account_id        INTEGER NOT NULL REFERENCES accounts (id) ON DELETE CASCADE,
        video_platform_id TEXT NOT NULL,
        day               TEXT NOT NULL,
        impressions       INTEGER NOT NULL,
        clicks            REAL NOT NULL,
        PRIMARY KEY (account_id, video_platform_id, day)
    ) WITHOUT ROWID;

    CREATE TABLE video_studio_stats (
        video_id           INTEGER PRIMARY KEY REFERENCES videos (id) ON DELETE CASCADE,
        ctr                REAL,
        impressions        INTEGER,
        avg_view_seconds   REAL,
        subscribers_gained INTEGER,
        updated_at         TEXT NOT NULL
    );
    """,
    # 10: comments waiting for an answer (see comments.py). Only the comments that have no
    # reply from the channel owner are kept, per video, replaced at each fetch. Linked to
    # the YouTube account, so a move to another channel keeps them.
    """
    ALTER TABLE accounts ADD COLUMN comments_synced_at TEXT;
    ALTER TABLE accounts ADD COLUMN comments_error TEXT;

    CREATE TABLE comments_to_answer (
        account_id        INTEGER NOT NULL REFERENCES accounts (id) ON DELETE CASCADE,
        comment_id        TEXT NOT NULL,
        video_platform_id TEXT NOT NULL,
        author            TEXT NOT NULL,
        text              TEXT NOT NULL,
        published_at      TEXT NOT NULL,
        likes             INTEGER NOT NULL DEFAULT 0,
        is_question       INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (account_id, comment_id)
    ) WITHOUT ROWID;
    CREATE INDEX comments_to_answer_video ON comments_to_answer (account_id, video_platform_id);
    """,
    # 11: unread emails per channel alias (see emails.py). Only the last count is kept.
    # NULL until the mailbox has been read once for the channel.
    """
    ALTER TABLE channels ADD COLUMN emails_unread INTEGER;
    ALTER TABLE channels ADD COLUMN emails_checked_at TEXT;
    """,
    # 12: change log of titles and thumbnails (see changes.py). One row each time the hourly
    # update sees a value different from the last known one. Removed with the video.
    """
    CREATE TABLE video_changes (
        id          INTEGER PRIMARY KEY,
        video_id    INTEGER NOT NULL REFERENCES videos (id) ON DELETE CASCADE,
        field       TEXT NOT NULL CHECK (field IN ('title', 'thumbnail')),
        old_value   TEXT NOT NULL,
        new_value   TEXT NOT NULL,
        detected_at TEXT NOT NULL
    );
    CREATE INDEX video_changes_video ON video_changes (video_id, detected_at);
    """,
    # 13: connection settings entered in the app (see connections.py). Secret values are
    # stored encrypted with the secret key; `secret` says which ones.
    """
    CREATE TABLE app_settings (
        key        TEXT PRIMARY KEY,
        value      TEXT NOT NULL,
        secret     INTEGER NOT NULL DEFAULT 0,
        updated_at TEXT NOT NULL
    );
    """,
    # 14: a Google sign-in can also add a channel (see studio.py): its state then belongs to
    # no account yet. `intent` says which: 'account' (connect that account) or 'new' (add the
    # channel Google's user picks). Pending states are minutes old: dropping them is harmless.
    """
    DROP TABLE google_oauth_states;
    CREATE TABLE google_oauth_states (
        state         TEXT PRIMARY KEY,
        account_id    INTEGER REFERENCES accounts (id) ON DELETE CASCADE,
        intent        TEXT NOT NULL DEFAULT 'account' CHECK (intent IN ('account', 'new')),
        code_verifier TEXT NOT NULL,
        created_at    INTEGER NOT NULL,
        CHECK (intent = 'new' OR account_id IS NOT NULL)
    );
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
        # Write-ahead logging, remembered by the database file: pages keep reading while a
        # refresh writes.
        conn.execute("PRAGMA journal_mode = WAL")
        migrate(conn)
    finally:
        conn.close()
