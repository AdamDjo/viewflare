"""public stats of every video, and the API quota spent each day.
Videos belong to an account, not a channel, so moving an account moves its videos.
Counts are NULL when the platform hides them (likes hidden, comments turned off).
"""

SQL = """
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
"""
