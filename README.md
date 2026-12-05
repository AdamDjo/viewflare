# ViewFlare

**One dashboard for all your channels.** ViewFlare is a self-hosted, open source app for creators who run several channels across YouTube, TikTok and Instagram.

> Status: early development. Nothing to install yet.

## What it does (planned)

- **Group by channel**: each channel is a group with its YouTube, TikTok, Instagram accounts and a contact email. Paste a link and ViewFlare fetches the name, avatar, banner and videos. Rename, move or archive anytime without losing history.
- **Every video, every number**: release date, views, likes, comments, plus YouTube Studio metrics (click-through rate, watch time, subscribers gained).
- **History**: hourly snapshots, so you can see what is growing and compare video launches.
- **Inbox count**: unread emails per channel alias (IMAP).
- **Grow**: launch alerts, a daily summary on Discord, traffic sources, retention, best time to post, fans and collabs.

ViewFlare is **read-only**: it never posts, replies or changes anything on your accounts.

## Self-hosted by design

You run your own copy with your own API keys. Your data stays on your machine.

## Project layout

- `backend/`: the Python app (FastAPI and SQLite) in `backend/viewflare/`, its tests in `backend/tests/`.
- `pyproject.toml`: Python dependencies and tool settings, at the root so every command runs from here.

## Run it locally (development)

Needs Python 3.12 or newer.

```sh
python -m venv .venv
.venv/Scripts/activate      # Windows; on macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env        # optional: every setting has a default
python -m viewflare
```

The API answers on http://127.0.0.1:8000/api (interactive docs at `/api/docs`). The web interface is coming next. The SQLite database is created on first run in `data/viewflare.db`.

ViewFlare has no login yet: keep `VIEWFLARE_HOST` on `127.0.0.1` unless a password-protected proxy sits in front of it.

Lint and tests:

```sh
ruff check . && ruff format --check .
pytest
```

## License

[GNU AGPL-3.0](LICENSE). You can use, modify and share ViewFlare freely. If you run a modified version as a service for others, you must publish your source code.
