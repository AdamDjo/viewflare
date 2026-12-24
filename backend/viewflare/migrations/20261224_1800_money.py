"""Money: the user's RPM ranges, the optional revenue access, the revenue Google reports per
day, and the Partner Program figures. Sign-ins gain the intent 'revenue'; pending ones are
minutes old, so dropping them is harmless.
"""

SQL = """
CREATE TABLE channel_rpm (
    channel_id INTEGER NOT NULL REFERENCES channels (id) ON DELETE CASCADE,
    format     TEXT NOT NULL CHECK (format IN ('video', 'short')),
    low        REAL NOT NULL,
    high       REAL NOT NULL,
    currency   TEXT NOT NULL,
    PRIMARY KEY (channel_id, format)
) WITHOUT ROWID;

CREATE TABLE revenue_access (
    account_id INTEGER PRIMARY KEY REFERENCES accounts (id) ON DELETE CASCADE
);

CREATE TABLE revenue_days (
    account_id INTEGER NOT NULL REFERENCES accounts (id) ON DELETE CASCADE,
    day        TEXT NOT NULL,
    format     TEXT NOT NULL,
    revenue    REAL NOT NULL,
    currency   TEXT NOT NULL,
    PRIMARY KEY (account_id, day, format)
) WITHOUT ROWID;

CREATE TABLE money_syncs (
    account_id    INTEGER PRIMARY KEY REFERENCES accounts (id) ON DELETE CASCADE,
    tried_at      TEXT NOT NULL,
    revenue_error TEXT,
    refused       INTEGER NOT NULL DEFAULT 0,
    watch_minutes REAL,
    short_views   INTEGER,
    watch_error   TEXT
);

DROP TABLE google_oauth_states;
CREATE TABLE google_oauth_states (
    state         TEXT PRIMARY KEY,
    account_id    INTEGER REFERENCES accounts (id) ON DELETE CASCADE,
    intent        TEXT NOT NULL DEFAULT 'account'
                  CHECK (intent IN ('account', 'new', 'revenue')),
    code_verifier TEXT NOT NULL,
    created_at    INTEGER NOT NULL,
    CHECK (intent = 'new' OR account_id IS NOT NULL)
);
"""
