"""Channel analytics per day and format, and the real format of each video.

`videos.format` is what YouTube says the video is (`short`, `video`, `live`); NULL until it
says, and the length decides meanwhile. `channel_analytics_days` holds one row per day and
format (`short`, `video`, `live`, or `other` when Google ties it to none). A figure Google did
not give is NULL, never 0. Averages over several days or formats are not stored: recompute
them by weighting `avg_view_percentage` by `views` (`engaged_views` is kept too: for Shorts,
`views` counts every start).

Rows belong to a Google connection, so disconnecting Google deletes them (cascade).
"""

SQL = """
ALTER TABLE videos ADD COLUMN format TEXT;

ALTER TABLE video_studio_stats ADD COLUMN avg_view_percentage REAL;

CREATE TABLE channel_analytics_syncs (
    account_id INTEGER PRIMARY KEY
        REFERENCES google_connections (account_id) ON DELETE CASCADE,
    synced_at  TEXT,
    error      TEXT
);

CREATE TABLE channel_analytics_days (
    account_id          INTEGER NOT NULL
        REFERENCES google_connections (account_id) ON DELETE CASCADE,
    day                 TEXT NOT NULL,
    format              TEXT NOT NULL,
    views               INTEGER,
    engaged_views       INTEGER,
    watch_minutes       REAL,
    avg_view_percentage REAL,
    subscribers_gained  INTEGER,
    subscribers_lost    INTEGER,
    shares              INTEGER,
    PRIMARY KEY (account_id, day, format)
) WITHOUT ROWID;
"""
