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
- `frontend/`: the web interface (React, TypeScript, Vite, Tailwind, shadcn/ui).
- `pyproject.toml`: Python dependencies and tool settings, at the root so every command runs from here.

## Run it locally (development)

Needs Python 3.12 or newer, and Node.js 24 or newer for the web interface.

### Backend (API)

```sh
python -m venv .venv
.venv/Scripts/activate      # Windows; on macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env        # optional: every setting has a default
python -m viewflare
```

The API answers on http://127.0.0.1:8000/api (interactive docs at `/api/docs`). The SQLite database is created on first run in `data/viewflare.db`.

With a YouTube API key, ViewFlare refreshes video stats every hour while it runs (less often for libraries too large for the daily quota) and keeps their history: hour by hour for the last 7 days and each video's first week, then one point a day. Set `VIEWFLARE_AUTO_REFRESH=off` to refresh only by hand.

> **Check YouTube's rules for your own copy.** With a plain API key, the [YouTube API Developer Policies](https://developers.google.com/youtube/terms/developer-policies) limit storing statistics to 30 days and restrict derived metrics such as the score, unless YouTube approves your project under its [derived metrics policy](https://developers.google.com/youtube/terms/derived-metrics-policy). ViewFlare does not enforce these limits: you run it with your own key, and you are responsible for how it is used.

ViewFlare has no login yet: keep `VIEWFLARE_HOST` on `127.0.0.1` unless a password-protected proxy sits in front of it.

### Web interface

The interface lives in `frontend/` (React, TypeScript, Vite, Tailwind CSS, shadcn/ui). With the backend running:

```sh
cd frontend
npm install
npm run dev                 # http://localhost:5173, /api is proxied to the backend
```

`npm run build` writes the interface into `backend/viewflare/web/`, and the backend then serves it at http://127.0.0.1:8000. Releases will ship this built interface, so people who install ViewFlare will never need Node.

### Checks

```sh
ruff check . && ruff format --check . && pytest
cd frontend && npm run lint && npm run build
```

## License

[GNU AGPL-3.0](LICENSE). You can use, modify and share ViewFlare freely. If you run a modified version as a service for others, you must publish your source code.
