"""A network turned off in Settings: hidden everywhere else, never called, nothing deleted."""

import contextlib
from datetime import timedelta

import database
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from test_switch import NOW, add_channel, iso

from viewflare.analytics import verdict
from viewflare.app import create_app
from viewflare.content.history import DAY, HOUR
from viewflare.core.config import Settings
from viewflare.core.db import connect
from viewflare.core.vault import Vault
from viewflare.jobs import discord, scheduler
from viewflare.platforms import google, instagram_api, tiktok_api, youtube

NETWORKS = ("youtube", "instagram", "tiktok")
SECRET_KEY = Fernet.generate_key().decode()


def make_settings(tmp_path) -> Settings:
    return Settings(
        database_url=database.URL,
        data_dir=tmp_path,
        secret_key=SECRET_KEY,
        youtube_api_key="test-key",
        google_client_id="client",
        google_client_secret="secret",
        google_redirect_uri="http://localhost:8000/api/google/callback",
        tiktok_client_key="app-key",
        tiktok_client_secret="app-secret",
        tiktok_redirect_uri="http://localhost:8000/api/tiktok/callback",
    )


@pytest.fixture
def calls(monkeypatch) -> list[str]:
    """Every request any network would have received. Recorded, then failed: the refresh
    loops swallow errors, so tests look at this list."""
    found: list[str] = []

    def sender(network: str):
        def send(*args, **kwargs):
            found.append(network)
            raise AssertionError(f"{network} was called")

        return send

    monkeypatch.setattr(youtube, "get_json", sender("youtube"))
    monkeypatch.setattr(google, "send", sender("youtube"))
    monkeypatch.setattr(instagram_api, "send", sender("instagram"))
    monkeypatch.setattr(tiktok_api, "send", sender("tiktok"))
    return found


def add_other(conn, channel: int, network: str) -> int:
    """A connected Instagram or TikTok account with one post and its history."""
    vault = Vault(SECRET_KEY)
    account = conn.execute(
        "INSERT INTO accounts (channel_id, platform, platform_id, handle, url) "
        "VALUES (%s, %s, %s, '@studio', '') RETURNING id",
        (channel, network, f"{network}-{channel}"),
    ).fetchone()[0]
    now = int(NOW.timestamp())
    video = conn.execute(
        "INSERT INTO videos (account_id, platform_id, media_type, title, published_at, views, "
        "synced_at) VALUES (%s, %s, 'video', %s, %s, 40, %s) RETURNING id",
        (
            account,
            f"{network}-post-{channel}",
            f"{network} post",
            iso(NOW - timedelta(days=10)),
            iso(NOW),
        ),
    ).fetchone()[0]
    conn.executemany(
        "INSERT INTO video_snapshots (video_id, taken_at, views) VALUES (%s, %s, %s)",
        [(video, now - 2 * DAY, 30), (video, now, 40)],
    )
    token = vault.encrypt("token")
    if network == "instagram":
        conn.execute(
            "INSERT INTO instagram_connections (account_id, access_token, connected_at) "
            "VALUES (%s, %s, %s)",
            (account, token, iso(NOW)),
        )
    else:
        conn.execute(
            "INSERT INTO tiktok_connections (account_id, open_id, access_token, refresh_token, "
            "access_expires_at, refresh_expires_at, scope, connected_at) "
            "VALUES (%s, 'open', %s, %s, %s, %s, '', %s)",
            (account, token, token, now + DAY, now + 30 * DAY, iso(NOW)),
        )
    return account


@pytest.fixture
def app(tmp_path, calls):
    """ "Lore" has all three networks, "Insta" only Instagram."""
    with TestClient(create_app(make_settings(tmp_path)), base_url="http://localhost") as client:
        conn = connect(database.URL)
        with conn.transaction():
            lore = add_channel(conn, "Lore")
            account = conn.execute("SELECT id FROM accounts").fetchone()["id"]
            conn.execute(
                "INSERT INTO google_connections (account_id, refresh_token, scope) "
                "VALUES (%s, %s, '')",
                (account, Vault(SECRET_KEY).encrypt("refresh")),
            )
            conn.execute("UPDATE channels SET avatar_url = 'https://yt.example/a.jpg'")
            add_other(conn, lore, "instagram")
            add_other(conn, lore, "tiktok")
            insta = conn.execute(
                "INSERT INTO channels (name) VALUES ('Insta') RETURNING id"
            ).fetchone()[0]
            add_other(conn, insta, "instagram")
        yield client, conn, lore, insta
        conn.close()


def turn(client, network: str, on: bool):
    return client.put(f"/api/networks/{network}", json={"on": on})


def refresh_everything(client, tmp_path) -> None:
    """The hourly tick and every manual or page-load request that could reach a network."""
    conn = connect(database.URL)
    with conn.transaction():
        conn.execute("DELETE FROM job_runs")
    conn.close()
    scheduler.AutoRefresh(database.URL, settings=make_settings(tmp_path)).tick()
    with contextlib.suppress(AssertionError):  # the fake sender, when YouTube is on
        client.post("/api/videos/refresh")
    for path in ("overview", "videos", "filter-channels", "channels", "connections", "summary"):
        assert client.get(f"/api/{path}").status_code == 200, path


def stored(conn) -> dict:
    tables = (
        "channels",
        "accounts",
        "videos",
        "video_snapshots",
        "comments_to_answer",
        "google_connections",
        "instagram_connections",
        "tiktok_connections",
    )
    return {
        table: conn.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"]
        for table in tables
    }


def listed_networks(client) -> set:
    return {n for c in client.get("/api/filter-channels").json() for n in c["networks"]}


def test_every_network_is_on_by_default_and_called(app, calls, tmp_path):
    client = app[0]

    assert client.get("/api/networks").json() == [{"id": n, "on": True} for n in NETWORKS]
    assert listed_networks(client) == set(NETWORKS)
    refresh_everything(client, tmp_path)

    assert set(calls) == set(NETWORKS)  # so an empty list below does mean something


@pytest.mark.parametrize("network", NETWORKS)
def test_a_network_that_is_off_is_hidden_and_never_called(app, calls, tmp_path, network):
    client, conn, lore, _ = app
    before = stored(conn)

    assert turn(client, network, False).status_code == 200
    refresh_everything(client, tmp_path)

    assert network not in calls
    assert listed_networks(client) == set(NETWORKS) - {network}
    videos = client.get("/api/videos").json()
    assert network not in videos["networks"]
    assert network not in {a["platform"] for c in videos["channels"] for a in c["accounts"]}
    assert client.get(f"/api/videos?network={network}").json()["total"] == 0
    cards = client.get("/api/overview").json()["channels"]
    assert network not in {s["network"] for c in cards for s in c["networks"]}
    assert stored(conn) == before  # nothing is deleted


def test_without_youtube_nothing_of_it_is_left(app, calls):
    client, conn, lore, _ = app
    assert client.get("/api/overview").json()["today"]
    turn(client, "youtube", False)

    overview = client.get("/api/overview").json()
    assert overview["today"] == [] and overview["highlights"] is None
    assert overview["moment"] is None and overview["youtube_accounts"] == 0
    assert {c["source"] for c in overview["channels"]} == {None}
    assert {c["avatar_url"] for c in overview["channels"]} == {None}  # loaded from Google
    for path in ("comments", "growth", "money", "insights", "traffic", "search-terms", "changes"):
        assert client.get(f"/api/{path}").json() == {"channels": []}, path
    assert client.get("/api/retention?video_id=1").json() == {"channels": []}
    assert client.get("/api/inbox-counts").json()["comments"] is None
    assert client.get("/api/connections").json()["setup"]["nothing_set_up"] is False
    offered = {f["key"] for f in client.get("/api/features").json()}
    assert offered == {
        "video_stats",
        "stats_history",
        "unread_emails",
        "discord_summary",
        "release_calendar",
    }
    summary = client.get("/api/summary").json()["text"]
    assert "youtube.com" not in summary and "comment" not in summary

    refused = [
        client.post(f"/api/channels/{lore}/google/connect"),
        client.post("/api/google/connect"),
        client.post(f"/api/channels/{lore}/revenue/connect"),
        client.delete(f"/api/channels/{lore}/google"),
        client.post("/api/channels", json={"youtube_url": "youtube.com/@studio"}),
        client.put("/api/connections/youtube", json={"api_key": "another-key"}),
    ]
    assert [r.status_code for r in refused] == [409] * len(refused)
    client.get("/api/google/callback?state=s&code=c", follow_redirects=False)
    assert calls == []


@pytest.mark.parametrize("network", ["instagram", "tiktok"])
def test_connecting_a_network_that_is_off_is_refused(app, calls, network):
    client, _, lore, _ = app
    turn(client, network, False)

    if network == "instagram":
        response = client.post(f"/api/channels/{lore}/instagram", json={"token": "IGAAtoken"})
        assert response.status_code == 422
    else:
        response = client.post(f"/api/channels/{lore}/tiktok/connect")
        assert response.status_code == 400
        account = client.get("/api/channels").json()[0]["accounts"]
        tiktok = next(a["id"] for a in account if a["platform"] == "tiktok")
        response = client.delete(f"/api/accounts/{tiktok}/tiktok")
        assert response.status_code == 409
        client.get("/api/tiktok/callback?state=s&code=c", follow_redirects=False)
    assert calls == []


def test_turning_a_network_back_on_restores_everything(app, tmp_path):
    client, conn, _, _ = app
    before = (client.get("/api/overview").json(), client.get("/api/videos").json()["total"])
    counts = stored(conn)
    for network in ("youtube", "instagram"):
        turn(client, network, False)
    with conn.transaction():
        conn.execute("INSERT INTO job_runs (job, started_at) VALUES ('videos', %s)", (iso(NOW),))

    for network in ("youtube", "instagram"):
        assert turn(client, network, True).status_code == 200

    after = (client.get("/api/overview").json(), client.get("/api/videos").json()["total"])
    assert after[1] == before[1]
    assert [c["networks"] for c in after[0]["channels"]] == [
        c["networks"] for c in before[0]["channels"]
    ]
    assert stored(conn) == counts
    # Read again at once rather than an hour after the last refresh.
    assert conn.execute("SELECT 1 FROM job_runs WHERE job = 'videos'").fetchone() is None


def test_the_last_network_stays_on(app):
    client = app[0]
    assert turn(client, "youtube", False).status_code == 200
    assert turn(client, "tiktok", False).status_code == 200

    response = turn(client, "instagram", False)

    assert response.status_code == 409
    assert response.json()["detail"]["message"] == "Keep at least one network on."
    on = {n["id"]: n["on"] for n in client.get("/api/networks").json()}
    assert on == {"youtube": False, "instagram": True, "tiktok": False}


def test_tiktok_has_no_switch_and_does_not_count_without_an_account(tmp_path, calls):
    with TestClient(create_app(make_settings(tmp_path)), base_url="http://localhost") as client:
        assert [n["id"] for n in client.get("/api/networks").json()] == ["youtube", "instagram"]
        assert turn(client, "youtube", False).status_code == 200
        assert turn(client, "instagram", False).status_code == 409


def test_the_switches_refuse_other_sites_and_unknown_networks(app):
    client = app[0]
    for headers in ({"Origin": "http://evil.example"}, {"Sec-Fetch-Site": "cross-site"}):
        response = client.put("/api/networks/youtube", json={"on": False}, headers=headers)
        assert response.status_code == 403
    assert turn(client, "myspace", False).status_code == 422
    assert all(n["on"] for n in client.get("/api/networks").json())


def test_instagram_only_lists_every_channel_and_leaves_the_others_out(app, calls, tmp_path):
    client, _, lore, insta = app
    turn(client, "youtube", False)
    turn(client, "tiktok", False)
    refresh_everything(client, tmp_path)

    assert set(calls) <= {"instagram"}
    listed = client.get("/api/filter-channels").json()
    assert [(c["id"], c["networks"]) for c in listed] == [
        (lore, ["instagram"]),
        (insta, ["instagram"]),
    ]


def test_discord_leaves_out_a_channel_whose_networks_are_all_off(app):
    client, conn, _, _ = app

    def names() -> list[str]:
        return [c.name for c in discord.build(conn, int(NOW.timestamp()))]

    assert names() == ["Lore", "Insta"]
    turn(client, "instagram", False)
    assert names() == ["Lore"]
    with conn.transaction():  # its unread emails are still worth telling
        conn.execute(
            "UPDATE channels SET email_alias = 'a@example.com', emails_unread = 2 "
            "WHERE name = 'Insta'"
        )
    assert names() == ["Lore", "Insta"]


def test_no_since_date_is_given_across_the_time_a_network_was_off():
    day = NOW.date() - timedelta(days=60)

    def series(gap: int) -> list:
        usual = [[(day + timedelta(n)).isoformat(), 100] for n in range(14)]
        low = [[(day + timedelta(14 + gap + n)).isoformat(), 5] for n in range(7)]
        return usual + low

    assert verdict.slowing_since(series(0)) == day + timedelta(14)
    assert verdict.slowing_since(series(20)) is None


def test_the_time_off_is_a_gap_not_a_drop(app, tmp_path):
    """Snapshots on both sides of three weeks off: the period says it is partial and no
    percentage, rise or fall is drawn from it."""
    client, conn, lore, _ = app
    now = int(NOW.timestamp())
    with conn.transaction():
        conn.execute("DELETE FROM video_snapshots")
        conn.execute(
            "UPDATE videos SET views_24h = NULL, rising = false, score = NULL, published_at = %s",
            (iso(NOW - timedelta(days=90)),),
        )
        for row in conn.execute("SELECT id FROM videos").fetchall():
            conn.executemany(
                "INSERT INTO video_snapshots (video_id, taken_at, views) VALUES (%s, %s, %s)",
                [
                    *[(row["id"], now - (60 - n) * DAY, n) for n in range(31)],
                    (row["id"], now - HOUR, 30),
                    (row["id"], now, 30),
                ],
            )
    turn(client, "youtube", False)
    turn(client, "youtube", True)

    card = next(c for c in client.get("/api/overview").json()["channels"] if c["id"] == lore)

    assert card["change"] is None
    assert card["verdict"]["word"] not in (verdict.SLOWING, verdict.SLOWING_LATELY)
    assert card["views_complete"] is False
    assert not any(value == 0 for _, value in card["daily_views"][-7:])
