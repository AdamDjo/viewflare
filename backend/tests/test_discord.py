"""The daily Discord summary: built from stored data, sent to a fake webhook only."""

import json
from datetime import UTC, datetime, timedelta
from urllib.error import HTTPError, URLError

import database
import pytest
from fastapi.testclient import TestClient
from test_videos import add_channel

from viewflare.app import create_app
from viewflare.core import features
from viewflare.core.config import Settings
from viewflare.core.db import connect, init_db
from viewflare.jobs import discord, scheduler
from viewflare.platforms import discord_api

# Built at runtime so secret scanners do not mistake it for a real webhook.
TOKEN = "t" * 40
WEBHOOK = f"https://discord.com/api/webhooks/123456789/{TOKEN}"
OTHER = f"https://discord.com/api/webhooks/987654321/{'u' * 40}"


class FakeResponse:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture(autouse=True)
def webhook(monkeypatch):
    """Stands in for Discord in every test: records each message, fails when `fail` is set."""

    class Fake:
        sent: list[dict] = []
        fail: Exception | None = None

        @classmethod
        def open(cls, request, timeout):
            if cls.fail:
                raise cls.fail
            cls.sent.append(
                {"url": request.full_url, "body": json.loads(request.data), "timeout": timeout}
            )
            return FakeResponse()

    monkeypatch.setattr(discord_api, "urlopen", Fake.open)
    return Fake


@pytest.fixture(autouse=True)
def no_cooldown(monkeypatch):
    from viewflare.api import connections as app_module

    monkeypatch.setattr(app_module, "KEY_TEST_COOLDOWN_SECONDS", 0)


def iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


NOW = datetime(2026, 12, 6, 9, 0, tzinfo=UTC)


def add_video(conn, channel_id, platform_id, title, views_24h, *, rising=False, synced=NOW):
    account = conn.execute(
        "SELECT id FROM accounts WHERE channel_id = %s", (channel_id,)
    ).fetchone()[0]
    with conn.transaction():
        conn.execute(
            "INSERT INTO videos (account_id, platform_id, title, published_at, views, "
            "synced_at, views_24h, rising) VALUES (%s, %s, %s, %s, 100, %s, %s, %s)",
            (account, platform_id, title, "2026-12-01T00:00:00Z", iso(synced), views_24h, rising),
        )


def add_comment(conn, channel_id, comment_id, *, question=False):
    account = conn.execute(
        "SELECT id FROM accounts WHERE channel_id = %s", (channel_id,)
    ).fetchone()[0]
    with conn.transaction():
        conn.execute(
            "INSERT INTO comments_to_answer (account_id, comment_id, video_platform_id, author, "
            "text, published_at, is_question) VALUES (%s, %s, 'v1', 'a', 'hi', %s, %s)",
            (account, comment_id, iso(NOW), question),
        )


@pytest.fixture
def channels(tmp_path):
    init_db(database.URL)
    lore = add_channel(tmp_path, "Lore", "UC1")
    raid = add_channel(tmp_path, "Raid", "UC2")
    conn = connect(database.URL)
    with conn.transaction():
        conn.execute(
            "UPDATE channels SET email_alias = 'lore@example.com', emails_unread = 2 WHERE id = %s",
            (lore,),
        )
    yield conn, lore, raid
    conn.close()


# --- values ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "host"),
    [
        (WEBHOOK, "discord.com"),
        (f"https://discordapp.com/api/webhooks/123456789/{TOKEN}", "discordapp.com"),
        (f"https://PTB.discord.com/api/v10/webhooks/123456789/{TOKEN}", "ptb.discord.com"),
        (f"  {WEBHOOK}  ", "discord.com"),
    ],
)
def test_discord_webhooks_are_rebuilt_from_their_checked_parts(url, host):
    assert discord_api.clean_webhook(url) == f"https://{host}/api/webhooks/123456789/{TOKEN}"


@pytest.mark.parametrize(
    "url",
    [
        "",
        f"http://discord.com/api/webhooks/1/{TOKEN}",
        f"https://evil.example/api/webhooks/1/{TOKEN}",
        f"https://discord.com.evil.example/api/webhooks/1/{TOKEN}",
        f"https://evil.discord.com/api/webhooks/1/{TOKEN}",
        f"https://evil.example/?https://discord.com/api/webhooks/1/{TOKEN}",
        f"https://evil.example#https://discord.com/api/webhooks/1/{TOKEN}",
        f"https://discord.com@evil.example/api/webhooks/1/{TOKEN}",
        f"https://user:pw@discord.com/api/webhooks/1/{TOKEN}",
        f"https://discord.com:8443/api/webhooks/1/{TOKEN}",
        f"https://discord.com:bad/api/webhooks/1/{TOKEN}",
        f"https://discord.com/api/webhooks/1/{TOKEN}?wait=true",
        f"https://discord.com/api/webhooks/1/{TOKEN}/../../x",
        f"https://127.0.0.1/api/webhooks/1/{TOKEN}",
        "https://discord.com/channels/1/2",
    ],
)
def test_anything_but_a_discord_webhook_is_refused(url):
    with pytest.raises(discord_api.SetupError):
        discord_api.clean_webhook(url)


@pytest.mark.parametrize("text", ["8:00", "24:00", "07:60", "noon", ""])
def test_a_time_must_be_hh_mm(text):
    with pytest.raises(discord_api.SetupError):
        discord.clean_time(text)


# --- the summary -------------------------------------------------------------------------


def test_summary_lists_growing_videos_comments_and_emails(channels):
    conn, lore, raid = channels
    add_video(conn, lore, "v1", "Slow one", 40)
    add_video(conn, lore, "v2", "Big one", 5000, rising=True)
    add_video(conn, lore, "v3", "Old numbers", 9000, synced=NOW - timedelta(days=1))
    add_comment(conn, lore, "c1", question=True)
    add_comment(conn, lore, "c2")
    text = discord.preview(conn, NOW)["text"]
    assert text.splitlines()[0] == "**ViewFlare · Sunday 6 December**"
    assert "🔥 Big one: +5,000 views in 24 h <https://www.youtube.com/watch?v=v2>" in text
    assert text.index("Big one") < text.index("Slow one")
    assert "Old numbers" not in text  # not updated for a day: says nothing about today
    assert "💬 2 comments to answer (1 question)" in text
    assert "✉️ 2 unread emails" in text
    assert "**Raid**\nNothing new." in text


def test_a_channel_with_the_summary_off_is_left_out(channels):
    conn, lore, raid = channels
    with conn.transaction():
        features.set_enabled(conn, raid, {"discord_summary": False})
        features.set_enabled(conn, lore, {"unread_emails": False, "comments_to_answer": False})
    add_comment(conn, lore, "c1")
    text = discord.preview(conn, NOW)["text"]
    assert "Raid" not in text
    assert "comment" not in text and "email" not in text


def test_titles_cannot_format_or_ping(channels, webhook):
    conn, lore, _ = channels
    add_video(conn, lore, "v1", "**Bold** [link](https://x.example) @everyone", 10)
    discord_api.send(WEBHOOK, discord.preview(conn, NOW)["text"])
    body = webhook.sent[0]["body"]
    assert "\\*\\*Bold\\*\\* \\[link\\]\\(https" in body["content"]
    assert body["allowed_mentions"] == {"parse": []}


def test_a_long_summary_stays_within_discord_limit(channels):
    conn, lore, _ = channels
    for index in range(40):
        name = f"Channel {index} " + "x" * 60
        with conn.transaction():
            conn.execute("INSERT INTO channels (name) VALUES (%s)", (name,))
    text = discord.preview(conn, NOW)["text"]
    assert len(text) <= discord.MAX_CHARS
    assert text.endswith("…more in ViewFlare.")


# --- sending -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (HTTPError(WEBHOOK, 404, "Not Found", {}, None), "does not know this webhook"),
        (HTTPError(WEBHOOK, 429, "Too Many", {}, None), "wait a moment"),
        (HTTPError(WEBHOOK, 500, "Oops", {}, None), "error 500"),
        (URLError(f"cannot reach {WEBHOOK}"), "could not be reached"),
    ],
)
def test_errors_never_show_the_webhook(webhook, error, message):
    webhook.fail = error
    with pytest.raises(discord_api.DiscordError) as caught:
        discord_api.send(WEBHOOK, "hi")
    assert message in str(caught.value)
    assert TOKEN not in str(caught.value)
    assert caught.value.__cause__ is None and caught.value.__suppress_context__


# --- the daily job -----------------------------------------------------------------------


def local(hour, minute=0, day=6):
    return datetime(2026, 12, day, hour, minute).astimezone()


def test_due_once_a_day_from_the_set_time(channels):
    conn, *_ = channels
    assert not discord.is_due(conn, "08:00", local(7, 59))
    assert discord.is_due(conn, "08:00", local(8, 0))
    assert discord.is_due(conn, "08:00", local(10, 30))
    # Missed by more than a few hours: wait for tomorrow rather than send it in the evening.
    assert not discord.is_due(conn, "08:00", local(11, 0))
    with conn.transaction():
        conn.execute(
            "INSERT INTO job_runs (job, started_at) VALUES (%s, %s)",
            (discord_api.JOB, iso(local(8, 1).astimezone(UTC))),
        )
    assert not discord.is_due(conn, "08:00", local(9, 0))
    assert discord.is_due(conn, "08:00", local(8, 0, day=7))


def test_the_run_is_recorded(channels, webhook):
    conn, *_ = channels
    discord.run_once(conn, Settings(discord_webhook_url=WEBHOOK))
    assert webhook.sent[0]["url"] == WEBHOOK
    run = discord_api.last_run(conn)
    assert run["ok"] is True and run["message"] == "Summary sent to Discord."

    webhook.fail = HTTPError(WEBHOOK, 404, "Not Found", {}, None)
    discord.run_once(conn, Settings(discord_webhook_url=WEBHOOK))
    run = discord_api.last_run(conn)
    assert run["ok"] is False and TOKEN not in run["message"]


def test_nothing_is_sent_without_a_webhook(channels, webhook):
    conn, *_ = channels
    discord.run_once(conn, Settings())
    assert webhook.sent == [] and discord_api.last_run(conn) is None


def test_the_scheduler_sends_at_the_set_time(tmp_path, webhook, monkeypatch):
    db = database.URL
    init_db(db)
    settings = Settings(database_url=db, data_dir=tmp_path, discord_webhook_url=WEBHOOK)
    refresher = scheduler.AutoRefresh(db, "", settings)
    monkeypatch.setattr(discord, "is_due", lambda conn, at, now=None: at == "08:00")
    refresher.tick()
    assert len(webhook.sent) == 1


# --- Settings > Connections --------------------------------------------------------------


def make_client(tmp_path, **overrides):
    settings = Settings(database_url=database.URL, data_dir=tmp_path / "data", **overrides)
    return TestClient(create_app(settings), base_url="http://localhost")


def test_save_the_webhook_encrypted_and_never_show_it(tmp_path, webhook):
    with make_client(tmp_path) as client:
        assert client.get("/api/connections").json()["discord"]["state"] == "not_set_up"
        saved = client.put(
            "/api/connections/discord", json={"webhook_url": WEBHOOK, "time": "07:30"}
        )
        assert saved.status_code == 200
        state = saved.json()["discord"]
        assert state == {
            "state": "ready",
            "source": "app",
            "error": None,
            "time": "07:30",
            "url_set": True,
            "last_sent_at": None,
        }
        assert TOKEN not in client.get("/api/connections").text
        # A blank URL keeps the saved one and only changes the time.
        assert client.put("/api/connections/discord", json={"time": "09:00"}).status_code == 200
    raw = (
        connect(database.URL)
        .execute("SELECT value, secret FROM app_settings WHERE key = 'discord_webhook_url'")
        .fetchone()
    )
    assert raw[1] == 1 and TOKEN not in raw[0]
    assert webhook.sent == []  # saving sends nothing


def test_bad_values_are_shown_next_to_their_field(tmp_path):
    with make_client(tmp_path) as client:
        missing = client.put("/api/connections/discord", json={"time": "08:00"})
        assert missing.status_code == 422
        assert missing.json()["detail"]["field"] == "webhook_url"
        wrong = client.put(
            "/api/connections/discord", json={"webhook_url": "https://x.example/hook"}
        )
        assert wrong.json()["detail"]["field"] == "webhook_url"
        late = client.put(
            "/api/connections/discord", json={"webhook_url": WEBHOOK, "time": "25:00"}
        )
        assert late.json()["detail"]["field"] == "time"


def test_send_a_test_to_the_typed_or_saved_webhook(tmp_path, webhook):
    with make_client(tmp_path) as client:
        assert client.post("/api/connections/discord/test", json={}).status_code == 422
        typed = client.post("/api/connections/discord/test", json={"webhook_url": OTHER})
        assert typed.json() == {"sent": True}
        client.put("/api/connections/discord", json={"webhook_url": WEBHOOK})
        assert client.post("/api/connections/discord/test", json={}).status_code == 200
        webhook.fail = HTTPError(WEBHOOK, 404, "Not Found", {}, None)
        failed = client.post("/api/connections/discord/test", json={})
        assert failed.status_code == 400 and TOKEN not in failed.text
    assert [sent["url"] for sent in webhook.sent] == [OTHER, WEBHOOK]
    assert webhook.sent[0]["body"]["content"].startswith("*Test from ViewFlare*\n**ViewFlare")


def test_env_webhook_wins_and_cannot_be_changed_here(tmp_path):
    with make_client(tmp_path, discord_webhook_url=WEBHOOK) as client:
        state = client.get("/api/connections").json()["discord"]
        assert state["source"] == "env" and state["state"] == "ready"
        assert (
            client.put("/api/connections/discord", json={"webhook_url": OTHER}).status_code == 409
        )
        # The time is not in .env: it can still be set here.
        assert client.put("/api/connections/discord", json={"time": "06:00"}).status_code == 200
        removed = client.delete("/api/connections/discord")
        assert removed.status_code == 409


def test_remove_the_webhook(tmp_path):
    with make_client(tmp_path) as client:
        client.put("/api/connections/discord", json={"webhook_url": WEBHOOK})
        removed = client.delete("/api/connections/discord").json()["discord"]
        assert removed["state"] == "not_set_up" and removed["url_set"] is False


def test_the_summary_is_visible_in_the_app(tmp_path):
    with make_client(tmp_path) as client:
        summary = client.get("/api/summary").json()
        assert summary["text"].startswith("**ViewFlare · ")
        assert summary["channels"] == []


def test_changes_from_another_page_are_refused(tmp_path, webhook):
    with make_client(tmp_path) as client:
        response = client.post(
            "/api/connections/discord/test",
            json={"webhook_url": WEBHOOK},
            headers={"Origin": "https://evil.example"},
        )
        assert response.status_code == 403
    assert webhook.sent == []


def test_a_failed_send_is_tried_again_later_the_same_day(channels):
    conn, *_ = channels
    with conn.transaction():
        conn.execute(
            "INSERT INTO job_runs (job, started_at, finished_at, ok) VALUES (%s, %s, %s, false)",
            (discord_api.JOB, iso(local(8, 0).astimezone(UTC)), iso(local(8, 0).astimezone(UTC))),
        )
    assert not discord.is_due(conn, "08:00", local(8, 5))
    assert discord.is_due(conn, "08:00", local(8, 15))


def test_a_bad_env_webhook_never_shows_up_in_errors(tmp_path, webhook):
    bad = f"discord.com/api/webhooks/1/{TOKEN}"  # no https://
    with pytest.raises(discord_api.DiscordError) as caught:
        discord_api.send(bad, "hi")
    assert TOKEN not in str(caught.value)
    assert webhook.sent == []
    with make_client(tmp_path, discord_webhook_url=bad) as client:
        state = client.get("/api/connections").json()["discord"]
        assert state["state"] == "error" and TOKEN not in str(state)
        failed = client.post("/api/connections/discord/test", json={})
        assert failed.status_code == 400 and TOKEN not in failed.text


def test_the_test_message_stays_within_discord_limit(tmp_path, webhook):
    with make_client(tmp_path) as client:
        conn = connect(database.URL)
        with conn.transaction():
            for index in range(40):
                conn.execute("INSERT INTO channels (name) VALUES (%s)", (f"C{index} " + "x" * 60,))
        conn.close()
        client.post("/api/connections/discord/test", json={"webhook_url": WEBHOOK})
    content = webhook.sent[0]["body"]["content"]
    assert len(content) <= discord.MAX_CHARS and content.endswith("…more in ViewFlare.")
