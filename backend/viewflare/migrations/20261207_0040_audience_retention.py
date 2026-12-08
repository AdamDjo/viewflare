"""Audience retention: the curve of how many viewers are still watching at each moment of a
video, from the YouTube Analytics API.

Rows belong to a Google connection, so disconnecting Google deletes them (cascade).
`points` is Google's curve as JSON, a list of [elapsed ratio, audience watch ratio,
relative retention performance]; NULL while Google has no curve for the video (too few
views yet). retention.py finds the biggest drop when reading, so the rule can change
without a new sync.
"""

SQL = """
CREATE TABLE retention_syncs (
    account_id INTEGER PRIMARY KEY
        REFERENCES google_connections (account_id) ON DELETE CASCADE,
    synced_at  TEXT,
    error      TEXT
);

CREATE TABLE retention_curves (
    account_id        INTEGER NOT NULL
        REFERENCES google_connections (account_id) ON DELETE CASCADE,
    video_platform_id TEXT NOT NULL,
    fetched_at        TEXT NOT NULL,
    points            TEXT,
    PRIMARY KEY (account_id, video_platform_id)
) WITHOUT ROWID;
"""
