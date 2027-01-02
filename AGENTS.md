# ViewFlare: instructions for AI agents

This repository is **public**. Never commit secrets, personal data, channel data, or notes about the maintainer.

## Rules

- Everything in this repository is in **English**: code, comments, commit messages, docs, UI strings. French is a translation only.
- Stack: Python and PostgreSQL (psycopg 3).
- Backend layout (`backend/viewflare/`): `api/` (routes, one file per area), `core/`, `platforms/`, `accounts/`, `channels/`, `content/`, `analytics/`, `inbox/`, `jobs/`, `migrations/`. Only `app.py` and `__main__.py` stay at the top level. A new module goes in the folder of its subject, never `utils` or `misc`.
- Imports go one way (checked by `backend/tests/test_layout.py`): `core/` imports no other folder but `migrations/`; `platforms/` only `core/`; only `api/`, `app.py` and `__main__.py` import `jobs/`, and only `api/` and `app.py` import `api/`; no circular import. Every `/api` route needs a session in accounts mode: `api/access.py` refuses by default. SQLAlchemy is only used by `accounts/`, for FastAPI Users. Routes hold no SQL or calculation that belongs in a module.
- Scheduled work runs in the worker (`jobs/worker.py`), never in the web app, and the worker applies no migration. Anything that fetches for a user holds `db.update_lock`; a platform client calls `deadline.check()` before each request.
- Each user's data is kept apart twice, in the code and by PostgreSQL row level security. A new personal table gets `user_id bigint NOT NULL DEFAULT viewflare_user_id()`, foreign keys that include it, `ENABLE` and `FORCE ROW LEVEL SECURITY` with its policy, and a row in `backend/tests/test_isolation.py`. A query that reads or changes such a table by ID, or scans it, filters on `user_id = viewflare_user_id()`. A new route gets a case in the same test.
- `open_db` names the user it works for, or `SYSTEM`, which sees no personal row. Background work goes user by user.
- Tables without row level security, on purpose: `users`, `oauth_accounts`, `sessions`, `invitations`, `sign_in_states` and `sign_in_attempts` (signing in happens before anyone is known), `api_usage` (the server's YouTube quota, nothing personal), `reporting_usage` (shared YouTube Reporting rate limit, nothing personal) and `schema_migrations` (the app's role has no right on it). `server_settings` is read by everyone signed in and written by the owner.
- A later migration that changes personal rows runs as the owner of the tables, whom `FORCE` also binds: lift it for those tables and restore it in the same migration.
- The app is **read-only** toward the platforms: never post, reply, follow or edit anything on an account.
- Use only official APIs. No scraping, no engagement exchange (sub4sub, follow-for-follow).
- Secrets (API keys, OAuth tokens, IMAP password, Discord webhook) live in `.env` or the local database, never in Git. Keep `.env.example` up to date with empty values.
- Channels are user-defined groups linked to accounts by platform ID, never by name: renaming or moving must never lose history.
- Every feature can be turned on or off per channel in Settings.
