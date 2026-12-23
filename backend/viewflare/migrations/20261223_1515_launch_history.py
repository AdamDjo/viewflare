"""First days of older videos, from the YouTube Analytics API, for the launch alert.

ViewFlare only knows hour by hour the launches it watched. For the others, `launch_history_days`
keeps the views of the Pacific day a video was released and of the day after, fetched once. A
figure Google did not give is NULL, never 0. `published` is the release time (Unix seconds)
they were asked for: a video whose release date changes is asked again.

Rows belong to a Google connection, so disconnecting Google deletes them (cascade).
"""

SQL = """
CREATE TABLE launch_history_days (
    video_id          INTEGER PRIMARY KEY REFERENCES videos (id) ON DELETE CASCADE,
    account_id        INTEGER NOT NULL
        REFERENCES google_connections (account_id) ON DELETE CASCADE,
    published         INTEGER NOT NULL,
    release_day_views INTEGER,
    next_day_views    INTEGER
);

CREATE TABLE launch_history_syncs (
    account_id INTEGER PRIMARY KEY
        REFERENCES google_connections (account_id) ON DELETE CASCADE,
    synced_at  TEXT,
    error      TEXT
);
"""
