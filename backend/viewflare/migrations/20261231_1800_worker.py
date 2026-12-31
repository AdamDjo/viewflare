"""The automatic updates run in a process of their own, the worker.

`worker_state` is its single row: when it was last seen, and how the last round of updates went.
It names nobody: anyone may read it, only the server (no user) writes it.

`update_turns` keeps, for each user, what the owner's status page needs: the short reason of
what failed and when the next update is due. It is the user's row like any other: the status
page reads them one user at a time.

`viewflare_has_migration` lets the worker wait until the web app has brought the database up
to date, without any right on the list of migrations.
"""

SQL = """
CREATE TABLE worker_state (
    id              boolean PRIMARY KEY DEFAULT true CHECK (id),
    seen_at         timestamptz,
    run_started_at  timestamptz,
    run_finished_at timestamptz,
    run_result      text COLLATE "C" CHECK (run_result IN ('ok', 'failed', 'interrupted')),
    run_updated     integer NOT NULL DEFAULT 0,
    run_failed      integer NOT NULL DEFAULT 0
);
ALTER TABLE worker_state ENABLE ROW LEVEL SECURITY;
ALTER TABLE worker_state FORCE ROW LEVEL SECURITY;
CREATE POLICY read_by_anyone ON worker_state FOR SELECT USING (true);
CREATE POLICY added_by_server ON worker_state FOR INSERT
    WITH CHECK ((SELECT viewflare_user_id()) IS NULL);
CREATE POLICY changed_by_server ON worker_state FOR UPDATE
    USING ((SELECT viewflare_user_id()) IS NULL)
    WITH CHECK ((SELECT viewflare_user_id()) IS NULL);

CREATE TABLE update_turns (
    user_id     bigint PRIMARY KEY DEFAULT viewflare_user_id()
                REFERENCES users (id) ON DELETE CASCADE,
    problem     text COLLATE "C",
    next_run_at timestamptz,
    changed_at  timestamptz NOT NULL
);
ALTER TABLE update_turns ENABLE ROW LEVEL SECURITY;
ALTER TABLE update_turns FORCE ROW LEVEL SECURITY;
CREATE POLICY own_rows ON update_turns
    USING (user_id = (SELECT viewflare_user_id()))
    WITH CHECK (user_id = (SELECT viewflare_user_id()));
ANALYZE update_turns;

CREATE FUNCTION viewflare_has_migration(wanted text) RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
    AS $$ SELECT EXISTS (SELECT 1 FROM public.schema_migrations WHERE name = wanted) $$;
"""
