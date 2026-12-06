"""Google sign-in and Studio metrics. A connection belongs to a YouTube account, so a
move to another channel keeps it. Tokens are stored encrypted (see vault.py); a state
row lives only between the click on "Connect" and Google's reply. Daily reach rows
come from the YouTube Reporting API; the figures per video are computed from them.
"""

SQL = """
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
"""
