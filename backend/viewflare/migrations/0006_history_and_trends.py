"""history of every video's counters, the figures computed from it, and the record of
the automatic refresh. A video that leaves its channel is first marked removed, so one
odd reply or a short spell as private does not erase its history.
Snapshot times are Unix seconds; the stats already stored become the first snapshot.
"""

SQL = """
ALTER TABLE videos ADD COLUMN removed_at TEXT;
ALTER TABLE videos ADD COLUMN views_24h INTEGER;
ALTER TABLE videos ADD COLUMN rising INTEGER NOT NULL DEFAULT 0;
ALTER TABLE videos ADD COLUMN score REAL;
ALTER TABLE videos ADD COLUMN score_peers INTEGER;

CREATE TABLE video_snapshots (
    video_id INTEGER NOT NULL REFERENCES videos (id) ON DELETE CASCADE,
    taken_at INTEGER NOT NULL,
    views    INTEGER,
    likes    INTEGER,
    comments INTEGER,
    PRIMARY KEY (video_id, taken_at)
) WITHOUT ROWID;
INSERT INTO video_snapshots (video_id, taken_at, views, likes, comments)
    SELECT id, CAST(strftime('%s', synced_at) AS INTEGER), views, likes, comments FROM videos;

-- The latest run of each background job. `finished_at` is NULL while it runs.
CREATE TABLE job_runs (
    job         TEXT PRIMARY KEY,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    ok          INTEGER,
    message     TEXT
);
"""
