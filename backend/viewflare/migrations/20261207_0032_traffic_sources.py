"""Traffic sources: where the views of each video, and of the whole channel, come from.

Rows belong to a Google connection, so disconnecting Google deletes them (cascade). Google's
own source codes are kept (YT_SEARCH, RELATED_VIDEO...); traffic.py groups them into plain
labels when reading, so the grouping can change without a new sync. An empty
`video_platform_id` holds the whole channel.
"""

SQL = """
CREATE TABLE traffic_syncs (
    account_id INTEGER PRIMARY KEY
        REFERENCES google_connections (account_id) ON DELETE CASCADE,
    synced_at  TEXT,
    error      TEXT
);

CREATE TABLE traffic_fetches (
    account_id        INTEGER NOT NULL
        REFERENCES google_connections (account_id) ON DELETE CASCADE,
    video_platform_id TEXT NOT NULL,
    fetched_at        TEXT NOT NULL,
    PRIMARY KEY (account_id, video_platform_id)
) WITHOUT ROWID;

CREATE TABLE traffic_views (
    account_id        INTEGER NOT NULL
        REFERENCES google_connections (account_id) ON DELETE CASCADE,
    video_platform_id TEXT NOT NULL,
    source            TEXT NOT NULL,
    views             INTEGER NOT NULL,
    PRIMARY KEY (account_id, video_platform_id, source)
) WITHOUT ROWID;
"""
