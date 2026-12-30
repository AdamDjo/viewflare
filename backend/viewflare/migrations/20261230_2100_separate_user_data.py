"""Each user's data is kept apart, by PostgreSQL itself.

Every personal table gets the user it belongs to, filled from the user set on the connection
(`viewflare.user_id`). Foreign keys between personal tables carry that user too, so a row can
never hang from somebody else's parent: PostgreSQL checks foreign keys without applying row
level security, which therefore cannot do it. Uniqueness becomes per user, so two users can
follow the same public channel. Row level security is enabled and forced: without a user on
the connection there is no row to read or to write.

The settings of the server (API clients and keys, mailbox) leave `app_settings`, which now
holds personal choices only. The rows already there become the owner's.

A later migration that changes personal rows must lift `FORCE ROW LEVEL SECURITY` for its
own duration: the schema owner is bound by it too, unless it is a superuser.
"""

_SERVER_KEYS = (
    "'google_client_id', 'google_client_secret', 'youtube_api_key', 'imap_host', "
    "'imap_port', 'imap_user', 'imap_password', 'setup_apis_enabled'"
)

# Every table holding the data of one user.
_PERSONAL = (
    "channels",
    "accounts",
    "channel_features",
    "channel_rpm",
    "videos",
    "video_snapshots",
    "video_changes",
    "scheduled_videos",
    "schedule_syncs",
    "job_runs",
    "app_settings",
    "comments_to_answer",
    "google_connections",
    "google_oauth_states",
    "instagram_connections",
    "tiktok_connections",
    "tiktok_oauth_states",
    "video_reach_days",
    "video_studio_stats",
    "revenue_access",
    "revenue_days",
    "money_syncs",
    "traffic_syncs",
    "traffic_fetches",
    "traffic_views",
    "retention_syncs",
    "retention_curves",
    "search_term_syncs",
    "search_term_fetches",
    "search_terms",
    "channel_analytics_syncs",
    "channel_analytics_days",
    "reach_source_jobs",
    "video_reach_source_days",
    "launch_history_days",
    "launch_history_syncs",
)

# The tables no other personal table owns: deleting the user deletes their rows, and the
# rest follows through the keys below.
_ROOTS = (
    "channels",
    "accounts",
    "job_runs",
    "app_settings",
    "google_oauth_states",
    "tiktok_oauth_states",
)

# (table, column, parent, parent's column, what deleting the parent does)
_KEYS = [
    ("accounts", "channel_id", "channels", "id", "SET NULL (channel_id)"),
    *[
        (table, "channel_id", "channels", "id", "CASCADE")
        for table in ("channel_features", "channel_rpm", "tiktok_oauth_states")
    ],
    *[
        (table, "account_id", "accounts", "id", "CASCADE")
        for table in (
            "videos",
            "scheduled_videos",
            "schedule_syncs",
            "comments_to_answer",
            "google_connections",
            "google_oauth_states",
            "instagram_connections",
            "tiktok_connections",
            "video_reach_days",
            "revenue_access",
            "revenue_days",
            "money_syncs",
        )
    ],
    *[
        (table, "video_id", "videos", "id", "CASCADE")
        for table in (
            "video_snapshots",
            "video_changes",
            "video_studio_stats",
            "launch_history_days",
        )
    ],
    *[
        (table, "account_id", "google_connections", "account_id", "CASCADE")
        for table in (
            "traffic_syncs",
            "traffic_fetches",
            "traffic_views",
            "retention_syncs",
            "retention_curves",
            "search_term_syncs",
            "search_term_fetches",
            "search_terms",
            "channel_analytics_syncs",
            "channel_analytics_days",
            "reach_source_jobs",
            "video_reach_source_days",
            "launch_history_days",
            "launch_history_syncs",
        )
    ],
]

_FUNCTIONS = """
-- The user of this connection; NULL when none is set, which matches no row.
CREATE FUNCTION viewflare_user_id() RETURNS bigint LANGUAGE sql STABLE PARALLEL SAFE
    AS $$ SELECT nullif(current_setting('viewflare.user_id', true), '')::bigint $$;

CREATE FUNCTION viewflare_is_owner() RETURNS boolean LANGUAGE sql STABLE PARALLEL SAFE
    AS $$ SELECT EXISTS (
        SELECT 1 FROM public.users WHERE id = public.viewflare_user_id() AND is_superuser
    ) $$;
"""

_BEFORE = f"""
CREATE TABLE server_settings (LIKE app_settings INCLUDING ALL);
INSERT INTO server_settings SELECT * FROM app_settings WHERE key IN ({_SERVER_KEYS});
DELETE FROM app_settings WHERE key IN ({_SERVER_KEYS});

-- Sign-ins in progress live ten minutes: they are started again.
DELETE FROM google_oauth_states;
DELETE FROM tiktok_oauth_states;
ALTER TABLE google_oauth_states DROP COLUMN user_id;
ALTER TABLE tiktok_oauth_states DROP COLUMN user_id;

-- The rows already there are the owner's, created here if nobody opened the app since accounts.
INSERT INTO users (email, hashed_password, is_superuser, is_verified)
SELECT 'owner@localhost', '!', true, true
WHERE NOT EXISTS (SELECT 1 FROM users WHERE is_superuser)
  AND (EXISTS (SELECT 1 FROM channels) OR EXISTS (SELECT 1 FROM accounts)
       OR EXISTS (SELECT 1 FROM app_settings) OR EXISTS (SELECT 1 FROM job_runs))
ON CONFLICT DO NOTHING;
SELECT set_config(
    'viewflare.user_id', coalesce((SELECT id::text FROM users WHERE is_superuser), ''), true
);
"""

# Existing rows take the value the default has while the column is added.
_COLUMNS = "".join(
    f"ALTER TABLE {table} ADD COLUMN user_id bigint NOT NULL DEFAULT viewflare_user_id();\n"
    for table in _PERSONAL
) + "".join(
    f"ALTER TABLE {table} ADD CONSTRAINT {table}_user_fkey FOREIGN KEY (user_id) "
    "REFERENCES users (id) ON DELETE CASCADE;\n"
    for table in _ROOTS
)

_UNIQUE = """
ALTER TABLE channels ADD CONSTRAINT channels_user_key UNIQUE (user_id, id);
ALTER TABLE accounts ADD CONSTRAINT accounts_user_key UNIQUE (user_id, id);
ALTER TABLE videos ADD CONSTRAINT videos_user_key UNIQUE (user_id, id);
ALTER TABLE google_connections
    ADD CONSTRAINT google_connections_user_key UNIQUE (user_id, account_id);

ALTER TABLE accounts DROP CONSTRAINT accounts_platform_platform_id_key;
ALTER TABLE accounts ADD CONSTRAINT accounts_user_platform_key
    UNIQUE (user_id, platform, platform_id);
DROP INDEX accounts_pending_handle;
CREATE UNIQUE INDEX accounts_pending_handle ON accounts (user_id, platform, handle)
    WHERE platform_id IS NULL;
ALTER TABLE job_runs DROP CONSTRAINT job_runs_pkey, ADD PRIMARY KEY (user_id, job);
ALTER TABLE app_settings DROP CONSTRAINT app_settings_pkey, ADD PRIMARY KEY (user_id, key);
"""

_FOREIGN = (
    "".join(
        f"ALTER TABLE {table} DROP CONSTRAINT {table}_{column}_fkey, "
        f"ADD CONSTRAINT {table}_{column}_fkey FOREIGN KEY (user_id, {column}) "
        f"REFERENCES {parent} (user_id, {key}) ON DELETE {action};\n"
        # A table with two keys on `account_id` has one of them per parent: see below.
        for table, column, parent, key, action in _KEYS
        if table != "launch_history_days"
    )
    + """
ALTER TABLE launch_history_days
    DROP CONSTRAINT launch_history_days_video_id_fkey,
    DROP CONSTRAINT launch_history_days_account_id_fkey,
    ADD CONSTRAINT launch_history_days_video_id_fkey FOREIGN KEY (user_id, video_id)
        REFERENCES videos (user_id, id) ON DELETE CASCADE,
    ADD CONSTRAINT launch_history_days_account_id_fkey FOREIGN KEY (user_id, account_id)
        REFERENCES google_connections (user_id, account_id) ON DELETE CASCADE;
"""
)

_SECURITY = (
    "".join(
        f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;\n"
        f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;\n"
        # In a subquery, the user is read once per statement instead of once per row.
        f"CREATE POLICY own_rows ON {table} USING (user_id = (SELECT viewflare_user_id())) "
        "WITH CHECK (user_id = (SELECT viewflare_user_id()));\n"
        # A column added with a default has no statistics, and nothing would gather them.
        f"ANALYZE {table};\n"
        for table in _PERSONAL
    )
    + """
-- Every user's requests use the server's settings; only the owner changes them.
ALTER TABLE server_settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE server_settings FORCE ROW LEVEL SECURITY;
CREATE POLICY read_by_users ON server_settings FOR SELECT
    USING (viewflare_user_id() IS NOT NULL);
CREATE POLICY changed_by_owner ON server_settings
    USING (viewflare_is_owner()) WITH CHECK (viewflare_is_owner());
"""
)

SQL = _FUNCTIONS + _BEFORE + _COLUMNS + _UNIQUE + _FOREIGN + _SECURITY
