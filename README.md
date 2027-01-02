# ViewFlare

**One dashboard for all your channels.** ViewFlare is a self-hosted, open source app for creators who run several channels across YouTube, TikTok and Instagram.

> Status: early development.

## What it does (planned)

- **Group by channel**: each channel is a group with its YouTube, TikTok, Instagram accounts and a contact email. Pick a network and connect it: ViewFlare takes the name, and for YouTube the avatar, banner and videos. Rename, move or archive anytime without losing history.
- **Every video, every number**: release date, views, likes, comments, plus YouTube Studio metrics (click-through rate, watch time, subscribers gained).
- **Release calendar**: one month of what every channel published and, for YouTube channels connected to Google, scheduled, with a mark where two channels release close together. A view of Videos; nothing can be moved or edited.
- **Comments to answer**: the comments of your recent videos that you have not replied to, questions first, each with a link to reply on YouTube. ViewFlare never replies itself.
- **History**: hourly snapshots, so you can see what is growing and compare video launches.
- **Inbox**: who is waiting for an answer, in one page: comments to answer, and the unread emails of each channel alias (IMAP, sender, subject and date only).
- **Grow**: launch alerts, a daily summary on Discord, traffic sources, retention, best time to post, fans and collabs.

ViewFlare is **read-only**: it never posts, replies or changes anything on your accounts.

## Self-hosted by design

You run your own copy with your own API keys. Your data stays on your machine.

## Install with Docker

You need [Git](https://git-scm.com) and [Docker](https://docs.docker.com/get-started/get-docker/) with Compose 2.24 or newer (Docker Engine 28 or newer on Linux).

```sh
git clone https://github.com/AdamDjo/viewflare
cd viewflare
cp .env.example .env
```

In `.env`, set `POSTGRES_PASSWORD` to a long password of your own, then:

```sh
docker compose up -d
```

It starts ViewFlare, its [automatic updates](#automatic-updates) and a PostgreSQL database that only they can reach. The first start builds the app and takes a few minutes. Then open http://localhost:8000: the setup assistant guides you. To change a setting (port, time zone...), fill it in `.env` and run `docker compose up -d` again; wrap a value that contains `$` in single quotes. Inside Docker, `VIEWFLARE_HOST`, `VIEWFLARE_DATA_DIR` and `VIEWFLARE_DATABASE_URL` are fixed by `compose.yaml`. The database keeps the password it was created with: changing `POSTGRES_PASSWORD` later locks ViewFlare out.

> **Coming from an earlier version?** ViewFlare moved from SQLite to PostgreSQL, and **SQLite data is not carried over**: it starts with an empty database, and channels are added and connected again. The old `viewflare.db` file is left where it is, untouched.

- **Update**: back up first, then `git pull` and `docker compose up -d --build`. Your data is kept. Coming from a version without the `worker` service, the same commands add it.
- **Stop**: `docker compose stop` (start again with `docker compose start`). ViewFlare also restarts with Docker unless you stopped it.
- **Remove the app, keep the data**: `docker compose down`. **Never add `-v`**: it deletes your data.

### Back up and restore

Your data is in the PostgreSQL database; the key that decrypts your tokens (`secret.key`) is in the app's volume. A backup needs both. Keep it outside the project, a new folder each time, and private: it gives access to your connected accounts.

```sh
mkdir ../viewflare-backup
docker compose exec db pg_dump -U viewflare -d viewflare -Fc -f /tmp/viewflare.dump
docker compose cp db:/tmp/viewflare.dump ../viewflare-backup/viewflare.dump
docker compose cp viewflare:/data/secret.key ../viewflare-backup/secret.key
docker compose exec db rm /tmp/viewflare.dump
```

(With `VIEWFLARE_SECRET_KEY` in `.env` there is no `secret.key` file: keep a copy of `.env` instead.)

The dump holds everybody's data. Take it as the database's own user, as above, or another superuser: a role that row level security applies to cannot dump the tables.

To restore, which **replaces** the current data:

```sh
docker compose up -d
docker compose stop viewflare worker
docker compose cp ../viewflare-backup/viewflare.dump db:/tmp/viewflare.dump
docker compose exec db dropdb -U viewflare --force viewflare
docker compose exec db createdb -U viewflare viewflare
docker compose exec db pg_restore -U viewflare -d viewflare --single-transaction --exit-on-error /tmp/viewflare.dump
docker compose exec db rm /tmp/viewflare.dump
docker compose run --rm --no-deps --user root -v ../viewflare-backup:/backup:ro viewflare sh -c "cp /backup/secret.key /data/secret.key && chown viewflare:viewflare /data/secret.key && chmod 600 /data/secret.key"
docker compose up -d
```

On a new machine, create `.env` first, then run the same commands.

### On a server (VPS)

`compose.yaml` publishes the port on `127.0.0.1` only: keep it that way. Without accounts, ViewFlare has no login, so reach it through an SSH tunnel: on your computer, run `ssh -L 8000:127.0.0.1:8000 you@your-server`, then open http://localhost:8000. To open it at an address of your own, turn accounts on (below) and put a tunnel or an HTTPS proxy on the same server in front of it.

## Automatic updates

The hourly updates, the daily Discord summary and the erasures due by date run in a process of their own, the **worker**, so that they never slow down the site. In Docker it is the `worker` service: the same image, no port, not given the database password, and healthy while it says it is alive. `docker compose logs worker` shows what it does.

- One round runs at a time, even with two workers: the second waits, and takes over if the first dies. A run cut in the middle is recorded as interrupted.
- Each person's updates have a time limit, so one large library does not hold up the others, and an error for one never stops the rest.
- The owner sees in **Settings > Automatic updates** whether it runs, the last and next run, who is in trouble and what waits to be erased.

`VIEWFLARE_AUTO_REFRESH=off` turns the updates off; erasures still run, so keep the worker running.

The worker checks every connected YouTube channel with Google once a day. When Google says access was withdrawn, the private figures read through it are erased 7 days later, unless the channel is connected again. The date shows next to **Reconnect Google**.

Without Docker, `python -m viewflare` starts the web app and the worker together, and both write to the same terminal. To run them apart, for instance as two services, use `python -m viewflare web` and `python -m viewflare worker`, with the same `.env`, data folder and secret key. The web app sets the database up; the worker waits for it.

## Accounts: sign in to ViewFlare

ViewFlare has two modes.

- **Local mode** (the default): no sign-in, one owner, this computer only.
- **Accounts mode** (`VIEWFLARE_ACCOUNTS=on`): people sign in with Google. It is required as soon as the app can be reached from elsewhere: ViewFlare refuses to start otherwise.

Signing in only reads who you are (`openid email profile`). Connecting a YouTube channel stays a separate step with its own permissions.

The owner invites people from **Settings > People**. **Remove access** there signs a person out and stops their updates; their data stays, and a new invitation opens the account again. Each person has their own channels, accounts, figures and Discord summary, and sees nothing of anyone else's: ViewFlare checks it in its code, and PostgreSQL checks it again with row level security. The Google client, the YouTube key and the mailbox are the server's: only the owner sees or changes them, and guests have no Emails tab.

In [Google Cloud Console](https://console.cloud.google.com/apis/credentials):

1. Set up **Google Auth Platform > Branding** and configure the audience, as in [Google sign-in](#google-sign-in-studio-metrics) below.
2. In **Clients**, open your *Web application* client (or create one) and add the **authorized redirect URI** `https://your-domain/api/auth/google/callback`. To try accounts on your computer, add `http://localhost:8000/api/auth/google/callback` (with `npm run dev`: `http://localhost:5173/api/auth/google/callback`).

Then in `.env`:

```sh
VIEWFLARE_ACCOUNTS=on
VIEWFLARE_OWNER_EMAIL=you@example.com
GOOGLE_CLIENT_ID=...
GOOGLE_CLIENT_SECRET=...
# Online only. With `npm run dev`, use http://localhost:5173 instead.
VIEWFLARE_PUBLIC_URL=https://your-domain
# Required online: the tunnel or proxy appends the visitor's address to X-Forwarded-For.
VIEWFLARE_BEHIND_PROXY=on
```

The first person to sign in with the verified address of `VIEWFLARE_OWNER_EMAIL` is the owner, tied to that Google account from then on: changing the setting later does not move the ownership. The client can be a separate one (`VIEWFLARE_SIGN_IN_CLIENT_ID` and `VIEWFLARE_SIGN_IN_CLIENT_SECRET`); sign-in reads these values from the environment only, never from Settings.

- **Proxy**: keep the original `Host` header. A Cloudflare tunnel does it and appends the visitor's address; with another proxy, check both.
- **Sessions** last 14 days and are kept in the database, so signing out ends them for good. Sign-in attempts are limited to 20 per client every 15 minutes.
- **Server secrets** (API keys, mailbox, Google client) can only be set in `.env` on an online app. For Studio metrics, also register `https://your-domain/api/google/callback`.

### Public pages

A service open to other people needs pages anyone can read, and Google asks for them to verify an app. With `VIEWFLARE_PUBLIC_PAGES=on`, ViewFlare serves a home page at `/`, and `/privacy`, `/terms` and `/contact`. Whoever is signed in still gets the app at `/`; everyone else reaches the sign-in screen at `/app`, where the app's own links (`/#/…`, invitations included) lead. Off (the default), nothing changes.

```sh
VIEWFLARE_PUBLIC_PAGES=on
VIEWFLARE_OPERATOR_NAME=Example Studio
VIEWFLARE_OPERATOR_COUNTRY=Exampleland
VIEWFLARE_CONTACT_EMAIL=contact@example.com
VIEWFLARE_BACKUP_DAYS=14
```

It needs accounts mode, and ViewFlare refuses to start with a setting missing. The pages are React, written to HTML by `npm run build` (the Docker image does it), so they read without JavaScript and are not served by `npm run dev`.

**Read the privacy policy and the terms before you turn them on** (`frontend/src/public/`): they describe what this code does, but you run the service and they speak for you. Have them checked for your country. Keeping backups no longer than you say, and limiting how long your server's logs are kept, are yours to do.

### Sharing the YouTube quota

One server has 10,000 YouTube units a day for everybody, and ViewFlare spends at most 9,000. In accounts mode, each guest has a limit of **5 YouTube channels** and **500 units a day** (a followed channel costs about 40 to 100). Change the default with **Settings > People > Guest limits**, or one person's from the menu on their row. The owner has no personal limit, and local mode has none at all.

- A guest at their daily limit gets no new reading of videos, comments and scheduled videos, and no Refresh, until the quota restarts at midnight Pacific time. Stored figures, Studio reports, the other networks, emails and Discord carry on.
- **Refresh** works once every 15 minutes for a guest.
- When the day gets tight, once two thirds of the budget are spent, Refresh and whoever has already used more than an equal share of it wait for the next day, and each round serves first whoever has used least.
- Lowering a limit deletes and hides nothing: the channels stay and keep being updated within the daily limit, and no other can be added.

**Settings > Automatic updates** shows the units used today, in total and per person. The sum per person can be higher than the total: a channel two people follow is read once and counted for each.

## Project layout

- `backend/`: the Python app (FastAPI and PostgreSQL) in `backend/viewflare/`, its tests in `backend/tests/`.
  - `app.py` builds the app, and `__main__.py` starts it, the worker or both.
  - `api/`: the routes, one file per area.
  - `core/`: settings, database, encryption, switches.
  - `platforms/`: clients for YouTube, Google, Instagram, TikTok and the Discord webhook.
  - `channels/`: channels, their accounts and how those are connected.
  - `content/`: videos and posts, their history, changes and releases.
  - `analytics/`: growth, money, traffic, retention, verdicts.
  - `inbox/`: emails and comments.
  - `jobs/`: the worker, its automatic updates and the daily Discord summary.
  - `migrations/`: the database changes, one file each.
- `frontend/`: the web interface (React, TypeScript, Vite, Tailwind, shadcn/ui).
- `pyproject.toml`: Python dependencies and tool settings, at the root so every command runs from here.

Imports go one way, and `backend/tests/test_layout.py` checks it: `core/` imports no other folder (it only loads `migrations/`), `platforms/` imports only `core/`, only `api/`, `jobs/`, `app.py` and `__main__.py` may import `jobs/`, only `api/` and `app.py` may import `api/`, and there is no circular import.

## Quick start

Install [Python](https://www.python.org/downloads/) 3.12 or newer, [Node.js](https://nodejs.org) 24 or newer and [Docker](https://docs.docker.com/get-started/get-docker/), which runs the development database. Then, from the project folder:

**Once, on a new machine:**

```sh
npm install
npm run setup
```

**Every time:**

```sh
npm run dev
```

Open http://localhost:5173. Press Ctrl+C to stop. Keys and accounts are added in the app, by the setup assistant.

## Run it locally (development)

`npm run dev` starts two programs, both reloading when you change the code: the API (Python, http://127.0.0.1:8000/api, interactive docs at `/api/docs`), which runs the [worker](#automatic-updates) beside it, and the web interface (Vite, port 5173, which forwards `/api` to the API). `npm run dev:api` and `npm run dev:web` start one of them.

`npm run dev` first starts a PostgreSQL database in Docker (`compose.dev.yaml`, on `127.0.0.1:54329`, apart from the database of `docker compose up`), then the app on your computer. The database keeps running when you stop the app: `docker compose -f compose.dev.yaml stop` stops it. `VIEWFLARE_DATABASE_URL` points to another database instead. A `.env` file is optional: copy `.env.example` only for a server or to override what Settings holds.

To run without Docker (`python -m viewflare`), set `VIEWFLARE_DATABASE_URL` to your own PostgreSQL database.

`VIEWFLARE_DATABASE_URL` names the user who owns the tables. ViewFlare uses it only to set the database up at start, then works as a second user it creates, `<database>_app`, which can only reach the rows of the person it is serving. The owner therefore needs the right to create roles: a superuser has it, otherwise run `ALTER ROLE <owner> CREATEROLE;` once.

### Setup assistant

On the first launch, ViewFlare opens a step-by-step assistant (about 8 minutes). In **Settings > Connections**, choose **Get started** or **Continue setup**. The owner configures one Google project for the server. Guests only authorize their own channels.

1. **Enable YouTube in Google Cloud**: one button opens Google Cloud with the YouTube Data, Analytics and Reporting APIs ready to enable.
2. **Your YouTube key**: create an API key on the Credentials page and paste it. ViewFlare tests it with one call (one quota unit) and stores it encrypted. `YOUTUBE_API_KEY` in `.env` still wins.
3. **Set up YouTube access** using the web client below.
4. **Connect your channels** one at a time.

With a YouTube API key, ViewFlare refreshes video stats every hour while it runs: videos up to 10 days old every time, older ones at least once a day, and comments when their number changes (less often for libraries too large for the daily quota) and keeps their history: hour by hour for the last 7 days and each video's first week, then one point a day. Set `VIEWFLARE_AUTO_REFRESH=off` to refresh only by hand.

> **Check YouTube's rules for your own copy.** With a plain API key, the [YouTube API Developer Policies](https://developers.google.com/youtube/terms/developer-policies) limit storing statistics to 30 days and restrict derived metrics such as the score, unless YouTube approves your project under its [derived metrics policy](https://developers.google.com/youtube/terms/derived-metrics-policy). ViewFlare does not enforce these limits: you run it with your own key, and you are responsible for how it is used.

### Google sign-in (Studio metrics)

Connect a channel to Google to get click-through rate, average view duration and percentage, and subscribers gained for each video, plus the channel's daily figures split by format (Shorts, videos, live). ViewFlare asks for two read-only permissions (`yt-analytics.readonly` and `youtube.readonly`) and stores the tokens encrypted. Real revenue is optional, per channel: on a channel's **Money** tab, **Use real revenue** asks for a third, read-only one (`yt-analytics-monetary.readonly`); it only returns figures for channels in the YouTube Partner Program. If your Google project lists its scopes (**Google Auth Platform > Data access**), add it there.

Open the setup assistant in **Settings > Connections** and choose **Set up YouTube access**. Follow the links in each step.

1. In [Google Cloud Console](https://console.cloud.google.com/apis/credentials), enable the **YouTube Analytics API** and the **YouTube Reporting API**.
2. Under **Google Auth Platform > Branding**, choose **External**. In **Audience > Testing**, add each Google account under **Test users**. ViewFlare invitations and YouTube permissions are separate. Testing access to YouTube can expire after seven days. For a wider rollout, complete branding and check Google's verification requirements before publishing.
3. In **Clients**, open an existing *Web application* or create one. Add the redirect address shown in ViewFlare to **Authorized redirect URIs**. Keep the separate sign-in address if you use accounts.
4. Save the JSON when Google creates the secret. Import it in ViewFlare or enter the client ID and secret. If lost, create a new secret on the same client and download it immediately. Confirm that existing installations can use the replacement before retiring the old secret.

This is done once for the whole Google project. Then, to add a channel, click **Add a channel > YouTube > Connect with Google**, sign in and pick the channel on Google's screen: it is added (name, avatar, banner, description) and connected in one go. A channel already in ViewFlare is recognised by its YouTube ID and just gets connected, with its history kept; an archived one is connected but not restored. To connect a channel added earlier by link, choose **Connect Google** beside its account in Settings. A channel without YouTube gets it from its "..." menu, **Add a network**. A Brand Account name on Google's screen can differ from the YouTube channel name.

Signed-in users with no channels can start from the welcome dialog or choose **Maybe later**. Google authorizes one selection at a time. The worker imports videos and stats after the channel is saved. ViewFlare shares a Reporting request budget across users and resumes delayed reports automatically. You do not need to reconnect when reports are pending.

The client secret and the Google tokens are stored encrypted in the database. The encryption key is created on first start in `data/secret.key` (outside Git, private to your user): back it up, because without it channels have to be connected again (back it up together with the database). On Windows the file inherits the folder permissions. A `VIEWFLARE_SECRET_KEY` in `.env` replaces that file.

**For servers**, `.env` still works and wins over what is saved in Settings: set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` (and `GOOGLE_REDIRECT_URI` if the address differs from `http://localhost:8000/api/google/callback`). Settings then shows "set in .env" and is read-only for them.

Google delivers these figures with a delay of one to two days. The click-through rate only exists from the day of the connection: Google builds its daily reach reports from then on. 
Keep `VIEWFLARE_HOST` on `127.0.0.1` unless [accounts](#accounts-sign-in-to-viewflare) are on.

The same sign-in reads each channel's **scheduled videos** for the release calendar (private videos with a publishing time, nothing else is stored). It costs one or two quota units per channel and refresh. Instagram and TikTok have no official way to read scheduled posts, so only their published ones are shown.

### Unread emails (IMAP)

Open **Settings > Connections > Mailbox > Set up** and enter the email address and password of the mailbox that receives every channel alias. The IMAP server is guessed from the address (change it under "Advanced"). **Test connection** signs in and opens the inbox read-only; the mailbox is saved only if that works. ViewFlare counts the unread emails sent to each channel's email address and shows the number on the Overview and in the menu. The Inbox lists the newest ones (sender, subject and date), read when you open it and never stored; bodies are never fetched. The mailbox is opened read-only: nothing is ever marked as read. Gmail and Outlook need an app password. The password is stored encrypted in the database.

For servers, set `IMAP_HOST`, `IMAP_USER` and `IMAP_PASSWORD` in `.env` (and `IMAP_PORT` if it is not 993). They win over what is saved in Settings.

### Connect Instagram

Read-only, with your own Meta app. You need an Instagram **professional** account (Business or Creator) and a Meta business portfolio; no Facebook Page is needed. No app review is needed for your own accounts.

1. In the [Meta App Dashboard](https://developers.facebook.com/apps), create an app for Instagram, owned by your business portfolio.
2. Open **Use cases > Manage messaging & content on Instagram > Customize > API setup with Unified login**. The tab only shows for an app owned by a business portfolio.
3. **Create new configuration**. In **Edit permissions**, keep only `instagram_basic` and `instagram_manage_insights`: ViewFlare needs nothing that can write. For the token expiration, choose **Never** if offered, else the longest. **Save**. ViewFlare does not use the redirect or login URL.
4. **Add account** to invite your Instagram account as an Instagram Tester. Accept the invite on instagram.com: **Settings > Website permissions > Apps and websites > Tester invites**.
5. **Generate token** and copy it. Meta shows it only once.
6. In ViewFlare, click **Add a channel > Instagram** and paste the token. For an existing channel, use **Add a network** in its **…** menu, or **Connect Instagram** beside its account in Settings.

A new channel is named after the account. When the token covers several accounts, ViewFlare asks which one. On a channel that already has an Instagram account, the token must cover that account.

Connect from the computer running ViewFlare: tokens are not accepted over the network. Posts, reels and their figures are then fetched every hour. ViewFlare cannot renew this token: when it stops working, Settings says **Reconnect Instagram**; generate a new one. To withdraw access, remove the app from your business portfolio.

Instagram figures are stored but not shown on the other pages yet: a line in Settings says how many posts were read.

### Connect TikTok

**Not yet tried with a real TikTok account.** Only the server side exists: there is no button in the interface yet.

Read-only, with your own TikTok app used in **sandbox** mode. TikTok does not approve apps for personal use, so do not submit yours for review; a sandbox needs none and takes up to 10 accounts.

1. At [developers.tiktok.com](https://developers.tiktok.com), create an app, then create a **sandbox** for it (**Sandbox** tab).
2. In the sandbox, add the **Login Kit** product for **Desktop**, with the redirect URI `http://localhost:8000/api/tiktok/callback` (your port, if you changed it).
3. In **Scopes**, keep `user.info.basic`, `user.info.profile` and `video.list`. ViewFlare needs nothing that can post.
4. Under **Sandbox settings > Target users**, add each of your TikTok accounts and sign in with it. TikTok says this can take up to an hour.
5. Put the sandbox's client key and client secret in `.env` as `TIKTOK_CLIENT_KEY` and `TIKTOK_CLIENT_SECRET`, then restart ViewFlare.

Sign in from the computer running ViewFlare: TikTok sends you back to `localhost`. Public videos, with their views, likes, comments and shares, are then fetched every hour. Tokens are stored encrypted and renewed automatically. TikTok gives no watch time and no comment text.

### Built interface

In `frontend/`, `npm run build` writes the interface into `backend/viewflare/web/`, and the backend then serves it at http://127.0.0.1:8000. Releases will ship this built interface, so people who install ViewFlare will never need Node.

### Checks

The tests run on the PostgreSQL of `npm run db`, in databases of their own that they drop afterwards (`VIEWFLARE_TEST_SERVER` names another server).

```sh
npm run db
ruff check . && ruff format --check . && pytest
cd frontend && npm run lint && npm run build
```

## License

[GNU AGPL-3.0](LICENSE). You can use, modify and share ViewFlare freely. If you run a modified version as a service for others, you must publish your source code.
