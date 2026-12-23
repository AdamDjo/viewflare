"""Thumbnail impressions and clicks per video, day and traffic source.

They come from a second reporting job (`channel_reach_combined_a1`) with its own job ID and
"read up to" marker, so a failure there never touches the overall figures. Impressions and
clicks are stored, never rates, so any period, channel or source can be recomputed. `source`
is Google's numeric traffic source code as the report gives it: `traffic.py` names it when
reading, so a code ViewFlare does not know yet is kept.

Rows belong to a Google connection, so disconnecting Google deletes them (cascade).
"""

SQL = """
CREATE TABLE reach_source_jobs (
    account_id  INTEGER PRIMARY KEY
        REFERENCES google_connections (account_id) ON DELETE CASCADE,
    job_id      TEXT,
    reach_after TEXT,
    error       TEXT
);

CREATE TABLE video_reach_source_days (
    account_id        INTEGER NOT NULL
        REFERENCES google_connections (account_id) ON DELETE CASCADE,
    day               TEXT NOT NULL,
    video_platform_id TEXT NOT NULL,
    source            TEXT NOT NULL,
    impressions       INTEGER NOT NULL,
    clicks            REAL NOT NULL,
    PRIMARY KEY (account_id, day, video_platform_id, source)
) WITHOUT ROWID;
"""
