"""channel details fetched from YouTube, and accounts known only by their @handle.
TikTok and Instagram accounts are stored from their link before those platforms are
connected: platform_id stays NULL until the platform's API gives it.
"""

SQL = """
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
"""
