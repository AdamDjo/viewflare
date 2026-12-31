"""Spend less of the YouTube quota.

`accounts.videos_listed_at` is when the whole uploads list was last read: between two full
readings only its first page is. `videos.comments_read` is the comment count a video had when
its comments were last read, and `comments_read_at` when: they are read again only when the
count changes, or once a day.

`user_api_usage` counts, per user and quota day, what each one's requests would have cost had
they been alone. It is theirs like any other row; `api_usage` keeps what the server really
spent.
"""

SQL = """
ALTER TABLE accounts ADD COLUMN videos_listed_at timestamptz;
ALTER TABLE videos ADD COLUMN comments_read bigint, ADD COLUMN comments_read_at timestamptz;

CREATE TABLE user_api_usage (
    user_id  bigint NOT NULL DEFAULT viewflare_user_id()
             REFERENCES users (id) ON DELETE CASCADE,
    platform text COLLATE "C" NOT NULL,
    day      text COLLATE "C" NOT NULL,
    units    bigint NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, platform, day)
);
ALTER TABLE user_api_usage ENABLE ROW LEVEL SECURITY;
ALTER TABLE user_api_usage FORCE ROW LEVEL SECURITY;
CREATE POLICY own_rows ON user_api_usage
    USING (user_id = (SELECT viewflare_user_id()))
    WITH CHECK (user_id = (SELECT viewflare_user_id()));
ANALYZE user_api_usage;
"""
