"""Settings > Connections: the Google client, the YouTube key, the mailbox, Discord."""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends, Request

from viewflare.accounts.users import CurrentUser
from viewflare.api.deps import Context, SignedIn, bad_request, server_owner
from viewflare.api.models import (
    DiscordSetup,
    DiscordTest,
    GoogleClient,
    MailboxLogin,
    YouTubeKey,
)
from viewflare.channels import connections
from viewflare.content import videos
from viewflare.core.db import Connection, transaction
from viewflare.inbox import emails
from viewflare.jobs import discord
from viewflare.platforms import discord_api, youtube

KEY_TEST_COOLDOWN_SECONDS = 3


def router(ctx: Context) -> APIRouter:
    api = APIRouter(prefix="/api")
    OWNER_ONLY = [Depends(server_owner), Depends(ctx.local_changes_only)]  # noqa: N806
    # When the server's key, or a user's webhook, was last tested: one every few seconds.
    last_key_test = [float("-inf")]
    last_discord_test: dict[int, float] = {}

    def _connections(conn: Connection) -> dict:
        return connections.status(conn, ctx.settings)

    def _env_webhook(user: CurrentUser) -> str | None:
        # The webhook of .env is the owner's: for anyone else it does not exist.
        return "env" if user.is_owner and ctx.settings.discord_webhook_url else None

    def _not_from_env(source: str | None) -> None:
        if source == "env":
            raise bad_request(None, "This is set in the .env file: change it there.", status=409)

    @api.get("/connections", dependencies=[Depends(ctx.same_site_only)])
    def get_connections(user: SignedIn) -> dict:
        """State and non-secret fields of Google and the mailbox. Never a secret."""
        with ctx.db(user) as conn:
            return _connections(conn)

    def _save_google(user: CurrentUser, client_id: str, client_secret: str) -> dict:
        _not_from_env(connections.google_source(ctx.settings))
        with ctx.db(user) as conn:
            values = {"google_client_id": client_id, "google_client_secret": client_secret}
            connections.save(conn, ctx.settings, values)
            return _connections(conn)

    @api.put("/connections/google", dependencies=OWNER_ONLY)
    def put_google(user: SignedIn, client: GoogleClient) -> dict:
        """Save the Google OAuth client pasted in the form."""
        try:
            client_id, client_secret = connections.clean_google(
                client.client_id, client.client_secret
            )
        except connections.SetupError as exc:
            raise bad_request("client_id", str(exc)) from exc
        return _save_google(user, client_id, client_secret)

    @api.post("/connections/google/file", dependencies=OWNER_ONLY)
    async def post_google_file(user: SignedIn, request: Request) -> dict:
        """Save the client file downloaded from Google (the raw JSON is the request body)."""
        limit = connections.MAX_CLIENT_FILE_BYTES
        too_big = "This file is too big to be the one Google gave you."
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > limit:
            raise bad_request(None, too_big, 413)
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > limit:
                raise bad_request(None, too_big, 413)
        try:
            client_id, client_secret = connections.parse_client_file(bytes(body))
        except connections.SetupError as exc:
            raise bad_request(None, str(exc)) from exc
        return _save_google(user, client_id, client_secret)

    @api.delete("/connections/google", dependencies=OWNER_ONLY)
    def delete_google(user: SignedIn) -> dict:
        """Forget the Google client saved in the app. Channels must be connected again."""
        _not_from_env(connections.google_source(ctx.settings))
        with ctx.db(user) as conn:
            connections.forget(conn, connections.GOOGLE_KEYS)
            return _connections(conn)

    @api.put("/connections/youtube", dependencies=OWNER_ONLY)
    def put_youtube(user: SignedIn, key: YouTubeKey) -> dict:
        """Test a YouTube Data API key with one cheap call (one quota unit), save it if it works."""
        _not_from_env("env" if ctx.settings.youtube_api_key else None)
        try:
            api_key = connections.clean_api_key(key.api_key)
        except connections.SetupError as exc:
            raise bad_request("api_key", str(exc)) from exc
        now = time.monotonic()
        if now - last_key_test[0] < KEY_TEST_COOLDOWN_SECONDS:
            raise bad_request("api_key", "Wait a few seconds, then try again.", status=429)
        last_key_test[0] = now
        with ctx.db(user) as conn:
            ctx.need_network(conn, "youtube", "api_key")
            if videos.quota_used(conn) >= videos.DAILY_QUOTA:
                raise bad_request(
                    "api_key", "The YouTube quota of today is used up. Try again tomorrow.", 429
                )
            videos.record_usage(conn, 1)  # a failed call costs quota too
            videos.charge(conn, 1)
            try:
                youtube.check_key(api_key)
            except youtube.YouTubeError as exc:
                raise bad_request("api_key", str(exc), status=400) from exc
            try:
                connections.save(conn, ctx.settings, {"youtube_api_key": api_key})
            except connections.SetupError as exc:
                raise bad_request("api_key", str(exc), status=400) from exc
            return _connections(conn)

    @api.delete("/connections/youtube", dependencies=OWNER_ONLY)
    def delete_youtube(user: SignedIn) -> dict:
        """Forget the YouTube key saved in the app."""
        _not_from_env("env" if ctx.settings.youtube_api_key else None)
        with ctx.db(user) as conn:
            connections.forget(conn, connections.YOUTUBE_KEYS)
            return _connections(conn)

    @api.post("/connections/setup/apis", dependencies=OWNER_ONLY)
    def post_apis_enabled(user: SignedIn) -> dict:
        """The user says the three Google APIs are turned on (step 1 of the assistant)."""
        with ctx.db(user) as conn:
            connections.save(conn, ctx.settings, {connections.APIS_FLAG: "1"})
            return _connections(conn)

    @api.post("/connections/mailbox", dependencies=OWNER_ONLY)
    def post_mailbox(user: SignedIn, login: MailboxLogin) -> dict:
        """Test the mailbox (sign in, open INBOX read-only) and save it when that works."""
        _not_from_env(connections.imap_source(ctx.settings))
        with ctx.db(user) as conn:
            try:
                user, host, port = connections.clean_mailbox(login.user, login.host, login.port)
            except connections.SetupError as exc:
                raise bad_request("user", str(exc)) from exc
            password = connections.password_to_try(
                conn, ctx.settings, login.password, host, port, user
            )
            if not password:
                raise bad_request("password", "Enter the password of the mailbox.")
            try:
                emails.check_mailbox(host, port, user, password)
            except emails.EmailError as exc:
                raise bad_request(None, str(exc), status=400) from exc
            connections.save(
                conn,
                ctx.settings,
                {
                    "imap_host": host,
                    "imap_port": str(port),
                    "imap_user": user,
                    "imap_password": password,
                },
            )
            with transaction(conn):  # read the mailbox again soon, and drop an old error
                emails.forget_last_run(conn)
            return _connections(conn)

    @api.delete("/connections/mailbox", dependencies=OWNER_ONLY)
    def delete_mailbox(user: SignedIn) -> dict:
        """Forget the mailbox saved in the app."""
        _not_from_env(connections.imap_source(ctx.settings))
        with ctx.db(user) as conn:
            connections.forget(conn, connections.IMAP_KEYS)
            with transaction(conn):
                emails.forget_last_run(conn)
            return _connections(conn)

    @api.put("/connections/discord", dependencies=[Depends(ctx.same_site_only)])
    def put_discord(user: SignedIn, setup: DiscordSetup) -> dict:
        """Save the webhook URL and the time of the daily summary. Sends nothing."""
        with ctx.db(user) as conn:
            try:
                time_of_day = discord.clean_time(setup.time)
            except discord_api.SetupError as exc:
                raise bad_request("time", str(exc)) from exc
            values = {"discord_time": time_of_day}
            if setup.webhook_url.strip():
                _not_from_env(_env_webhook(user))
                try:
                    values["discord_webhook_url"] = discord_api.clean_webhook(setup.webhook_url)
                except discord_api.SetupError as exc:
                    raise bad_request("webhook_url", str(exc)) from exc
            elif not ctx.current(conn).discord_webhook_url:
                raise bad_request("webhook_url", "Paste the webhook URL copied from Discord.")
            connections.save(conn, ctx.settings, values)
            return _connections(conn)

    @api.delete("/connections/discord", dependencies=[Depends(ctx.same_site_only)])
    def delete_discord(user: SignedIn) -> dict:
        """Forget the Discord webhook saved in the app: no more daily summary."""
        _not_from_env(_env_webhook(user))
        with ctx.db(user) as conn:
            connections.forget(conn, ("discord_webhook_url",))
            with transaction(conn):
                discord_api.forget_last_run(conn)
            return _connections(conn)

    @api.post("/connections/discord/test", dependencies=[Depends(ctx.same_site_only)])
    def test_discord(user: SignedIn, test: DiscordTest) -> dict[str, bool]:
        """Send today's summary now, marked as a test, to the typed or the saved webhook."""
        with ctx.db(user) as conn:
            if test.webhook_url.strip():
                try:
                    url = discord_api.clean_webhook(test.webhook_url)
                except discord_api.SetupError as exc:
                    raise bad_request("webhook_url", str(exc)) from exc
            else:
                url = ctx.current(conn).discord_webhook_url
                if not url:
                    raise bad_request("webhook_url", "Paste the webhook URL copied from Discord.")
            now = time.monotonic()
            if now - last_discord_test.get(user.id, float("-inf")) < KEY_TEST_COOLDOWN_SECONDS:
                raise bad_request(None, "Wait a few seconds, then try again.", status=429)
            last_discord_test[user.id] = now
            text = discord.preview(conn, note="*Test from ViewFlare*")["text"]
            try:
                discord_api.send(url, text)
            except discord_api.DiscordError as exc:
                raise bad_request(None, str(exc), status=400) from exc
            return {"sent": True}

    @api.get("/summary")
    def get_summary(user: SignedIn) -> dict:
        """Today's summary, the same one Discord gets. Reads the database only."""
        with ctx.db(user) as conn:
            return discord.preview(conn)

    return api
