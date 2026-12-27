"""Scheduled YouTube videos, for the release calendar.

They have their own table on purpose: a video that is not out yet must never reach a figure,
a verdict, an alert or a summary, and everything that draws one reads `videos`.
"""

SQL = """
CREATE TABLE scheduled_videos (
    account_id       INTEGER NOT NULL REFERENCES accounts (id) ON DELETE CASCADE,
    platform_id      TEXT NOT NULL,
    title            TEXT NOT NULL,
    publish_at       TEXT NOT NULL,
    thumbnail_url    TEXT,
    duration_seconds INTEGER,
    PRIMARY KEY (account_id, platform_id)
);

CREATE TABLE schedule_syncs (
    account_id INTEGER PRIMARY KEY REFERENCES accounts (id) ON DELETE CASCADE,
    uploads_id TEXT,
    synced_at  TEXT,
    error      TEXT
);
"""
