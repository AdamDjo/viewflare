# ViewFlare

**One dashboard for all your channels.** ViewFlare is a self-hosted, open source app for creators who run several channels across YouTube, TikTok and Instagram.

> Status: early development. Nothing to install yet.

## What it does (planned)

- **Group by channel**: each channel is a group with its YouTube, TikTok, Instagram accounts and a contact email. Paste a link and ViewFlare fetches the name, avatar, banner and videos. Rename, move or archive anytime without losing history.
- **Every video, every number**: release date, views, likes, comments, plus YouTube Studio metrics (click-through rate, watch time, subscribers gained).
- **Comments to answer**: the comments of your recent videos that you have not replied to, questions first, each with a link to reply on YouTube. ViewFlare never replies itself.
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
cp .env.example .env        # optional: only for servers; Google and the mailbox are set up in Settings
python -m viewflare
```

The API answers on http://127.0.0.1:8000/api (interactive docs at `/api/docs`). The SQLite database is created on first run in `data/viewflare.db`.

### Setup assistant

On the first launch, ViewFlare opens a step-by-step assistant (about 3 minutes). You can reopen it from **Settings > Connections > Setup assistant**.

1. **Your YouTube key**: one button turns on the YouTube Data API in your own Google project; create an API key on the Credentials page and paste it. ViewFlare tests it with one call (one quota unit) and stores it encrypted. `YOUTUBE_API_KEY` in `.env` still wins. The key is yours, so nobody shares your daily quota.
2. **Connect your channels**: click **Connect with Google** and pick your channel. No Google Cloud project, consent screen or JSON file is needed: ViewFlare ships a read-only sign-in client.

With a YouTube API key, ViewFlare refreshes video stats every hour while it runs (less often for libraries too large for the daily quota) and keeps their history: hour by hour for the last 7 days and each video's first week, then one point a day. Set `VIEWFLARE_AUTO_REFRESH=off` to refresh only by hand.

> **Check YouTube's rules for your own copy.** With a plain API key, the [YouTube API Developer Policies](https://developers.google.com/youtube/terms/developer-policies) limit storing statistics to 30 days and restrict derived metrics such as the score, unless YouTube approves your project under its [derived metrics policy](https://developers.google.com/youtube/terms/derived-metrics-policy). ViewFlare does not enforce these limits: you run it with your own key, and you are responsible for how it is used.

### Google sign-in (Studio metrics)

Connect a channel to Google to get click-through rate, average view duration and subscribers gained for each video. ViewFlare only asks for two read-only permissions (`yt-analytics.readonly` and `youtube.readonly`, the second one only to know which channel you picked) and stores the tokens encrypted. Public stats never use this sign-in: they use your own YouTube key. See the [privacy policy](https://viewflare.olad.io/privacy).

**Built-in client (default).** ViewFlare ships one Google sign-in client of type *Desktop app*, the type Google documents for installed apps. It signs in through `http://127.0.0.1:<port>/api/google/callback` on the port ViewFlare really listens on (any port works), with PKCE. Google says the secret of such a client is not confidential, so it is committed in `backend/viewflare/builtin_client.py`. It is only used when ViewFlare runs on this computer. If a release has no built-in client yet, the assistant asks for your own client instead (below).

**Your own client (advanced, e.g. a server).** A client from **Settings > Connections > Google** or from `.env` always wins over the built-in one:

1. In [Google Cloud Console](https://console.cloud.google.com/apis/credentials), enable the **YouTube Analytics API** and the **YouTube Reporting API**.
2. In **Google Auth Platform > Branding**, click Get started and fill the short form, picking **External** as the audience (Internal only exists for Google Workspace). Then open **Audience** and click **Publish app**, so the status is "In production" (in *Testing*, Google blocks the sign-in with "Access blocked", error 403, and drops connections after 7 days). Google then shows "Google hasn't verified this app": click **Advanced**, then **Go to** your project name.
3. In **Clients**, create a client of type *Web application* and add the redirect address shown in the window (with a Copy button) as an **authorized redirect URI**.
4. Download the JSON file Google offers and drop it in the window (or paste the client ID and secret).

To add a channel, click **Add a channel > Connect with Google**, sign in and pick the channel on Google's screen: it is added (name, avatar, banner, description) and connected in one go. A channel already in ViewFlare is recognised by its YouTube ID and just gets connected, with its history kept; an archived one is connected but not restored. To connect a channel added earlier by link, open its "..." menu and choose **Connect Google**. For a brand channel, pick it on Google's account screen.

The client secret and the Google tokens are stored encrypted in the database. The encryption key is created on first start in `data/secret.key` (outside Git, private to your user): back it up, because without it channels have to be connected again (it sits next to the database, so a backup of `data/` holds both). On Windows the file inherits the folder permissions. A `VIEWFLARE_SECRET_KEY` in `.env` replaces that file.

**For servers**, `.env` still works and wins over what is saved in Settings: set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` (and `GOOGLE_REDIRECT_URI` if the address differs from `http://localhost:8000/api/google/callback`). Settings then shows "set in .env" and is read-only for them.

Google delivers these figures with a delay of one to two days. The click-through rate only exists from the day of the connection: Google builds its daily reach reports from then on. 
ViewFlare has no login yet: keep `VIEWFLARE_HOST` on `127.0.0.1` unless a password-protected proxy sits in front of it.

### Unread emails (IMAP)

Open **Settings > Connections > Mailbox > Set up** and enter the email address and password of the mailbox that receives every channel alias. The IMAP server is guessed from the address (change it under "Advanced"). **Test connection** signs in and opens the inbox read-only; the mailbox is saved only if that works. ViewFlare counts the unread emails sent to each channel's email address and shows the number on the Overview. It opens the mailbox read-only: nothing is ever marked as read. Gmail and Outlook need an app password. The password is stored encrypted in the database.

For servers, set `IMAP_HOST`, `IMAP_USER` and `IMAP_PASSWORD` in `.env` (and `IMAP_PORT` if it is not 993). They win over what is saved in Settings.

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

## Maintainer setup (one time)

Only the maintainer does this, once, for the built-in Google client and the public site.

1. **Google Cloud**, project `viewflare`: enable the YouTube Analytics API, YouTube Reporting API (and YouTube Data API for testing).
2. **Auth Platform > Branding**: app name ViewFlare, home page `https://viewflare.olad.io`, privacy policy `https://viewflare.olad.io/privacy`, authorized domain `olad.io`.
3. **Domain**: verify `olad.io` in [Google Search Console](https://search.google.com/search-console) (add the DNS TXT record at Cloudflare). In Cloudflare DNS add a `CNAME` record `viewflare` to `adamdjo.github.io` (DNS only, grey cloud). In the GitHub repository, **Settings > Pages**: source *GitHub Actions*, custom domain `viewflare.olad.io`, tick *Enforce HTTPS*. The workflow `.github/workflows/pages.yml` publishes `site/` when it changes on `main`.
4. **Auth Platform > Data access**: add the scopes `yt-analytics.readonly` and `youtube.readonly`. **Audience**: *External*, then **Publish app** (status "In production").
5. **Clients > Create client**, type **Desktop app**, name `ViewFlare`. Copy the client ID and secret into `CLIENT_ID` and `CLIENT_SECRET` in `backend/viewflare/builtin_client.py`, and commit. The file is allowed in `.gitleaks.toml` and `.gitguardian.yaml`; it is the only place for them.
6. **Before 100 users**: until verified, Google caps the app at 100 users and shows "Google hasn't verified this app". In **Auth Platform > Verification Center**, submit the app for verification (sensitive scopes: a short video of the sign-in, the justification for each scope, links to the home page and privacy policy).
