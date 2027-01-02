# ViewFlare: instructions for AI agents

This repository is **public**. Never commit secrets, personal data, channel data, or notes about the maintainer.

## Rules

- Everything in this repository is in **English**: code, comments, commit messages, docs, UI strings. French is a translation only.
- Stack: Python and PostgreSQL (psycopg 3).
- Backend layout (`backend/viewflare/`): `api/` (routes, one file per area), `core/`, `platforms/`, `accounts/`, `channels/`, `content/`, `analytics/`, `inbox/`, `jobs/`, `migrations/`. Only `app.py` and `__main__.py` stay at the top level. A new module goes in the folder of its subject, never `utils` or `misc`.
- Imports go one way (checked by `backend/tests/test_layout.py`): `core/` imports no other folder but `migrations/`; `platforms/` only `core/`; only `api/` and `app.py` import `jobs/` or `api/`; no circular import. Every `/api` route needs a session in accounts mode: `api/access.py` refuses by default. SQLAlchemy is only used by `accounts/`, for FastAPI Users. Routes hold no SQL or calculation that belongs in a module.
- The app is **read-only** toward the platforms: never post, reply, follow or edit anything on an account.
- Use only official APIs. No scraping, no engagement exchange (sub4sub, follow-for-follow).
- Secrets (API keys, OAuth tokens, IMAP password, Discord webhook) live in `.env` or the local database, never in Git. Keep `.env.example` up to date with empty values.
- Channels are user-defined groups linked to accounts by platform ID, never by name: renaming or moving must never lose history.
- Every feature can be turned on or off per channel in Settings.
