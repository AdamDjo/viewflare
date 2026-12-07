"""Search terms: the YouTube searches that brought viewers to each video and to the channel.

Rows belong to a Google connection, so disconnecting Google deletes them (cascade). An empty
`video_platform_id` holds the whole channel's top terms over the last 28 days; a video's rows
cover its whole life. Only the top terms Google returns are kept (25 at most).
"""

SQL = """
CREATE TABLE search_term_syncs (
    account_id INTEGER PRIMARY KEY
        REFERENCES google_connections (account_id) ON DELETE CASCADE,
    synced_at  TEXT,
    error      TEXT
);

CREATE TABLE search_term_fetches (
    account_id        INTEGER NOT NULL
        REFERENCES google_connections (account_id) ON DELETE CASCADE,
    video_platform_id TEXT NOT NULL,
    fetched_at        TEXT NOT NULL,
    PRIMARY KEY (account_id, video_platform_id)
) WITHOUT ROWID;

CREATE TABLE search_terms (
    account_id        INTEGER NOT NULL
        REFERENCES google_connections (account_id) ON DELETE CASCADE,
    video_platform_id TEXT NOT NULL,
    term              TEXT NOT NULL,
    views             INTEGER NOT NULL,
    PRIMARY KEY (account_id, video_platform_id, term)
) WITHOUT ROWID;
"""
