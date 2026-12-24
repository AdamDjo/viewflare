"""TikTok: the tokens of each connected account, and the sign-ins under way.

`videos` and `video_snapshots` are shared with the other networks: nothing is added to them.
"""

SQL = """
CREATE TABLE tiktok_connections (
    account_id         INTEGER PRIMARY KEY REFERENCES accounts (id) ON DELETE CASCADE,
    open_id            TEXT NOT NULL,
    access_token       TEXT NOT NULL,
    refresh_token      TEXT NOT NULL,
    access_expires_at  INTEGER NOT NULL,
    refresh_expires_at INTEGER NOT NULL,
    scope              TEXT NOT NULL,
    connected_at       TEXT NOT NULL,
    needs_reconnect    INTEGER NOT NULL DEFAULT 0,
    synced_at          TEXT,
    error              TEXT
);

CREATE TABLE tiktok_oauth_states (
    state         TEXT PRIMARY KEY,
    channel_id    INTEGER REFERENCES channels (id) ON DELETE CASCADE,
    code_verifier TEXT NOT NULL,
    created_at    INTEGER NOT NULL
);
"""
