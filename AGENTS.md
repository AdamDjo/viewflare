# ViewFlare: instructions for AI agents

This repository is **public**. Never commit secrets, personal data, channel data, or notes about the maintainer.

## Rules

- Everything in this repository is in **English**: code, comments, commit messages, docs, UI strings. French is a translation only.
- Stack: Python and SQLite.
- The app is **read-only** toward the platforms: never post, reply, follow or edit anything on an account.
- Use only official APIs. No scraping, no engagement exchange (sub4sub, follow-for-follow).
- Secrets (API keys, OAuth tokens, IMAP password, Discord webhook) live in `.env` or the local database, never in Git. Keep `.env.example` up to date with empty values.
- Channels are user-defined groups linked to accounts by platform ID, never by name: renaming or moving must never lose history.
- Every feature can be turned on or off per channel in Settings.
