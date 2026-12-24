"""Instagram: the token of each connected account, and what posts and reels add to videos.

`videos` and `video_snapshots` are shared with YouTube; the account says which network a row
belongs to. A figure the network does not give is NULL, never 0.
"""

SQL = """
CREATE TABLE instagram_connections (
    account_id      INTEGER PRIMARY KEY REFERENCES accounts (id) ON DELETE CASCADE,
    access_token    TEXT NOT NULL,
    connected_at    TEXT NOT NULL,
    refreshed_at    TEXT,
    expires_at      TEXT NOT NULL,
    needs_reconnect INTEGER NOT NULL DEFAULT 0,
    synced_at       TEXT,
    error           TEXT
);

ALTER TABLE videos ADD COLUMN media_type TEXT;
ALTER TABLE videos ADD COLUMN reach INTEGER;
ALTER TABLE videos ADD COLUMN shares INTEGER;
ALTER TABLE videos ADD COLUMN saves INTEGER;
ALTER TABLE videos ADD COLUMN avg_watch_seconds REAL;
ALTER TABLE videos ADD COLUMN insights_at TEXT;

ALTER TABLE video_snapshots ADD COLUMN reach INTEGER;
ALTER TABLE video_snapshots ADD COLUMN shares INTEGER;
ALTER TABLE video_snapshots ADD COLUMN saves INTEGER;
ALTER TABLE video_snapshots ADD COLUMN avg_watch_seconds REAL;
"""
