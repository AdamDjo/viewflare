"""A channel turned off: still synced and in the Inbox, but no conclusion or alert."""

from datetime import UTC, datetime, timedelta

import database
import pytest
from fastapi.testclient import TestClient
from test_videos import FakeYouTube, video_item

from viewflare.analytics import growth, overview
from viewflare.app import create_app
from viewflare.content.history import DAY, HOUR
from viewflare.core import features, switch
from viewflare.core.config import Settings
from viewflare.core.db import connect
from viewflare.inbox import comments
from viewflare.jobs import discord
from viewflare.platforms import youtube

NOW = datetime.now(UTC).replace(microsecond=0)


def iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def settings(tmp_path) -> Settings:
    return Settings(database_url=database.URL, data_dir=tmp_path, youtube_api_key="test-key")


def client_for(tmp_path) -> TestClient:
    return TestClient(create_app(settings(tmp_path)), base_url="http://localhost")


def add_channel(conn, name: str) -> int:
    """A channel whose videos give every kind of conclusion: a rising one, a launch above
    usual, a slow one and a comment to answer."""
    channel = conn.execute(
        "INSERT INTO channels (name) VALUES (%s) RETURNING id", (name,)
    ).fetchone()[0]
    account = conn.execute(
        "INSERT INTO accounts (channel_id, platform, platform_id, videos_synced_at, "
        "comments_synced_at) VALUES (%s, 'youtube', %s, %s, %s) RETURNING id",
        (channel, f"UC{name}", iso(NOW), iso(NOW)),
    ).fetchone()[0]
    now = int(NOW.timestamp())
    # (id, age, views, last 24 hours, rising, score)
    rows = [
        ("launch", 30 * HOUR, 900, 900, True, None),
        ("slow", 3 * DAY, 10, 5, False, 0.2),
        *[(f"old{n}", (10 + n) * DAY, 100, 1, False, 1.0) for n in range(6)],
    ]
    for key, age, views, day, rising, score in rows:
        published = NOW - timedelta(seconds=age)
        video = conn.execute(
            "INSERT INTO videos (account_id, platform_id, title, published_at, duration_seconds, "
            "views, views_24h, rising, score, synced_at) "
            "VALUES (%s, %s, %s, %s, 600, %s, %s, %s, %s, %s) RETURNING id",
            (
                account,
                f"{name}-{key}",
                f"{name} {key}",
                iso(published),
                views,
                day,
                rising,
                score,
                iso(NOW),
            ),
        ).fetchone()[0]
        start = now - age
        conn.executemany(
            "INSERT INTO video_snapshots (video_id, taken_at, views) VALUES (%s, %s, %s)",
            [
                (video, start + HOUR, 1),
                (video, min(start + DAY, now - 1), views),
                (video, now, views),
            ],
        )
    conn.execute(
        "INSERT INTO comments_to_answer (account_id, comment_id, video_platform_id, author, "
        "text, published_at, is_question) VALUES (%s, %s, %s, 'a', 'hi?', %s, true)",
        (account, f"c-{name}", f"{name}-slow", iso(NOW)),
    )
    return channel


@pytest.fixture
def app(tmp_path):
    with client_for(tmp_path) as client:
        conn = connect(database.URL)
        with conn.transaction():
            lore = add_channel(conn, "Lore")
            raid = add_channel(conn, "Raid")
        yield client, conn, lore, raid
        conn.close()


def turn(client, channel: int, on: bool):
    return client.put(f"/api/channels/{channel}/switch", json={"on": on})


def channels_in(items: list[dict], key: str = "channel_id") -> set:
    return {item[key] for item in items if item[key] is not None}


def test_off_is_saved_and_survives_a_restart(app, tmp_path):
    client, _, lore, raid = app

    assert turn(client, lore, False).json()["off"] is True
    with client_for(tmp_path) as restarted:
        listed = restarted.get("/api/filter-channels").json()

    assert {c["id"]: c["off"] for c in listed} == {lore: True, raid: False}
    assert turn(client, lore, True).json()["off"] is False


def test_the_switch_refuses_other_sites_and_unknown_channels(app):
    client, _, lore, _ = app
    path = f"/api/channels/{lore}/switch"

    assert (
        client.put(path, json={"on": False}, headers={"Origin": "http://evil.example"}).status_code
        == 403
    )
    assert (
        client.put(path, json={"on": False}, headers={"Sec-Fetch-Site": "cross-site"}).status_code
        == 403
    )
    assert client.put(path, json={"on": False}, headers={"Host": "evil.example"}).status_code == 403
    assert turn(client, 999, False).status_code == 404
    assert {c["off"] for c in client.get("/api/channels").json()} == {False}


def test_overview_leaves_out_a_channel_that_is_off(app):
    client, _, lore, raid = app
    before = client.get("/api/overview").json()
    assert channels_in(before["channels"], "id") == {lore, raid}
    assert lore in channels_in(before["today"])
    turn(client, lore, False)

    body = client.get("/api/overview").json()

    assert channels_in(body["channels"], "id") == {raid}
    assert body["channels_off"] == 1
    assert channels_in(body["today"]) == {raid}
    assert body["moment"]["channel_id"] == raid
    highlights = body["highlights"]
    assert lore not in {h["channel_id"] for h in (highlights["works"], highlights["fix"]) if h}
    menu = {c["id"]: c["needs_look"] for c in client.get("/api/filter-channels").json()}
    assert menu == {lore: False, raid: True}
    assert channels_in(client.get("/api/growth").json()["channels"], "id") == {raid}
    assert channels_in(client.get("/api/insights").json()["channels"], "id") == {raid}


def test_its_comments_are_not_a_to_do(app):
    client, conn, lore, raid = app
    turn(client, lore, False)
    turn(client, raid, False)

    body = client.get("/api/overview").json()

    # What concerns the whole app, such as automatic refresh being off, is still said.
    assert {i["kind"] for i in body["today"]} <= {"problem"}
    assert body["channels"] == [] and body["channels_off"] == 2
    assert comments.counts(conn) == (2, 2)
    assert comments.counts(conn, skip={lore, raid}) == (0, 0)


def test_its_own_page_keeps_the_figures_and_draws_no_conclusion(app):
    client, _, lore, _ = app
    before = client.get(f"/api/overview?channel_id={lore}").json()["channels"][0]
    turn(client, lore, False)

    body = client.get(f"/api/overview?channel_id={lore}").json()
    (card,) = body["channels"]

    assert card["off"] is True
    assert card["views"] == before["views"]
    assert card["daily_views"] == before["daily_views"]
    assert [card[k] for k in ("verdict", "change", "video", "publishing_time")] == [None] * 4
    assert body["today"] == [] and body["moment"] is None
    (growth,) = client.get(f"/api/growth?channel_id={lore}").json()["channels"]
    assert growth["off"] is True and growth["actions"] == []


def test_growth_figures_stay_without_change_weak_step_or_advice(app):
    client, conn, lore, _ = app
    account = conn.execute("SELECT id FROM accounts WHERE channel_id = %s", (lore,)).fetchone()[0]
    with conn.transaction():
        conn.execute(
            "INSERT INTO google_connections (account_id, refresh_token, scope) "
            "VALUES (%s, 'x', 'x')",
            (account,),
        )
        # 120 days of figures, the last 28 far below the usual.
        conn.executemany(
            "INSERT INTO channel_analytics_days (account_id, day, format, views, "
            "avg_view_percentage, subscribers_gained, subscribers_lost) "
            "VALUES (%s, %s, 'video', %s, 50, 1, 0)",
            [
                (account, (NOW - timedelta(days=ago)).date().isoformat(), 10 if ago < 29 else 100)
                for ago in range(1, 121)
            ],
        )
    on = client.get(f"/api/growth?channel_id={lore}").json()["channels"][0]["funnel"]
    assert on["weakest"] == {"step": "views", "format": "long"}
    turn(client, lore, False)

    off = client.get(f"/api/growth?channel_id={lore}").json()["channels"][0]["funnel"]

    cell = off["steps"]["views"]["long"]
    assert cell["value"] == on["steps"]["views"]["long"]["value"]
    assert cell["previous"] == on["steps"]["views"]["long"]["previous"]
    assert cell["change"] is None and cell["move"] is None
    assert off["weakest"] is None and off["summary"] is None


def test_its_videos_stay_listed_without_verdict(app):
    client, _, lore, raid = app
    before = client.get("/api/videos").json()
    turn(client, lore, False)

    body = client.get("/api/videos").json()

    assert body["total"] == before["total"]
    by_channel = {
        channel: [v for v in body["videos"] if v["channel_id"] == channel]
        for channel in (lore, raid)
    }
    assert all(v["verdict"] is None and not v["rising"] for v in by_channel[lore])
    assert all(v["verdict"] for v in by_channel[raid])
    assert any(v["rising"] for v in by_channel[raid])
    assert {name: body["chips"][name] * 2 for name in ("look", "rising")} == {
        name: before["chips"][name] for name in ("look", "rising")
    }


def test_discord_says_nothing_about_a_channel_that_is_off(app):
    client, conn, lore, _ = app
    now = int(NOW.timestamp())
    assert "Lore launch" in discord.to_text(discord.build(conn, now), NOW)
    turn(client, lore, False)

    text = discord.to_text(discord.build(conn, now), NOW)

    assert "Lore" not in text and "Raid" in text


def test_the_inbox_and_its_counts_do_not_change(app):
    client, _, lore, _ = app
    listed, counts = client.get("/api/comments").json(), client.get("/api/inbox-counts").json()
    assert counts["comments"] == 2
    turn(client, lore, False)

    assert client.get("/api/comments").json() == listed
    assert client.get("/api/inbox-counts").json() == counts


def test_the_sync_keeps_recording_its_figures(app, monkeypatch):
    client, conn, lore, _ = app
    fake = FakeYouTube(
        {"UCLore": [video_item("new", iso(NOW - timedelta(days=1)), viewCount="5")], "UCRaid": []}
    )
    monkeypatch.setattr(youtube, "get_json", fake)
    turn(client, lore, False)

    assert client.post("/api/videos/refresh").status_code == 200

    found = conn.execute(
        "SELECT count(*) FROM video_snapshots s JOIN videos v ON v.id = s.video_id "
        "WHERE v.platform_id = 'new'"
    ).fetchone()[0]
    assert found == 1


def test_on_again_keeps_history_and_settings_and_sends_no_old_alert(app):
    client, conn, lore, _ = app
    with conn.transaction():
        features.set_enabled(conn, lore, {"launch_alert": False, "search_terms": False})
    before = features.enabled_for(conn, lore)
    points = conn.execute("SELECT count(*) FROM video_snapshots").fetchone()[0]
    turn(client, lore, False)

    turn(client, lore, True)

    assert features.enabled_for(conn, lore) == before
    assert conn.execute("SELECT count(*) FROM video_snapshots").fetchone()[0] == points
    assert switch.off_channels(conn) == set()
    # Three days later, the launch it missed while off is too old to be told.
    later = int(NOW.timestamp()) + 3 * DAY
    videos = overview._load_videos(conn, later)
    assert not [
        i
        for i in overview._today(
            videos,
            [],
            {lore: "Lore", lore + 1: "Raid"},
            {"enabled": True, "last_run": None},
            later,
            limit=None,
        )
        if i["kind"].startswith("launch")
    ]


def test_archiving_works_as_before_and_is_its_own_state(app):
    client, conn, lore, raid = app
    turn(client, lore, False)

    archived = client.patch(f"/api/channels/{lore}", json={"archived": True}).json()

    assert archived["archived_at"] and archived["off"] is True
    assert [c["id"] for c in client.get("/api/channels").json()] == [raid]
    assert client.get("/api/overview").json()["channels_off"] == 0
    restored = client.patch(f"/api/channels/{lore}", json={"archived": False}).json()
    assert restored["archived_at"] is None and restored["off"] is True
    assert comments.counts(conn) == (2, 2)  # both are back in the counts


def test_its_refresh_error_is_not_an_alert(app):
    client, conn, lore, _ = app
    with conn.transaction():
        conn.execute(
            "UPDATE accounts SET videos_error = 'YouTube is away' WHERE channel_id = %s", (lore,)
        )
    assert lore in channels_in(client.get("/api/overview").json()["today"])
    turn(client, lore, False)

    today = client.get("/api/overview").json()["today"]

    assert "YouTube is away" not in [item["detail"] for item in today]


def test_a_note_keeps_its_dates_but_not_the_start_of_a_comparison():
    note = "Views to Dec 21 · history from Dec 1 · compared from Dec 28, 2026"
    assert growth._without_comparison(note) == "Views to Dec 21 · history from Dec 1"
