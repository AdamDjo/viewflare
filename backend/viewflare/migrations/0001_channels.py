"""channels and the platform accounts linked to them.
Accounts are identified by (platform, platform_id), never by name, so renaming a
channel or moving an account to another channel keeps its history.
"""

SQL = """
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
"""
