"""change log of titles and thumbnails (see changes.py). One row each time the hourly
update sees a value different from the last known one. Removed with the video.
"""

SQL = """
CREATE TABLE video_changes (
    id          INTEGER PRIMARY KEY,
    video_id    INTEGER NOT NULL REFERENCES videos (id) ON DELETE CASCADE,
    field       TEXT NOT NULL CHECK (field IN ('title', 'thumbnail')),
    old_value   TEXT NOT NULL,
    new_value   TEXT NOT NULL,
    detected_at TEXT NOT NULL
);
CREATE INDEX video_changes_video ON video_changes (video_id, detected_at);
"""
