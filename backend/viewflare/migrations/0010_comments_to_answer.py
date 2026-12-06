"""comments waiting for an answer (see comments.py). Only the comments that have no
reply from the channel owner are kept, per video, replaced at each fetch. Linked to
the YouTube account, so a move to another channel keeps them.
"""

SQL = """
ALTER TABLE accounts ADD COLUMN comments_synced_at TEXT;
ALTER TABLE accounts ADD COLUMN comments_error TEXT;

CREATE TABLE comments_to_answer (
    account_id        INTEGER NOT NULL REFERENCES accounts (id) ON DELETE CASCADE,
    comment_id        TEXT NOT NULL,
    video_platform_id TEXT NOT NULL,
    author            TEXT NOT NULL,
    text              TEXT NOT NULL,
    published_at      TEXT NOT NULL,
    likes             INTEGER NOT NULL DEFAULT 0,
    is_question       INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (account_id, comment_id)
) WITHOUT ROWID;
CREATE INDEX comments_to_answer_video ON comments_to_answer (account_id, video_platform_id);
"""
