import re

import database
import pytest
from fastapi.testclient import TestClient

from viewflare.app import create_app
from viewflare.core.config import Settings
from viewflare.core.db import MIGRATIONS, applied_names, connect, open_db
from viewflare.platforms import youtube

CHANNEL_ID = "UC" + "x" * 22

YOUTUBE_REPLY = {
    "items": [
        {
            "id": CHANNEL_ID,
            "snippet": {
                "title": "Lore Hunter",
                "description": "Stories from Azeroth.",
                "customUrl": "@lorehunter",
                "thumbnails": {"high": {"url": "https://yt3.example/avatar.jpg"}},
            },
            "brandingSettings": {"image": {"bannerExternalUrl": "https://yt3.example/banner"}},
        }
    ]
}


def make_client(tmp_path, api_key: str = "") -> TestClient:
    return TestClient(
        create_app(Settings(database_url=database.URL, data_dir=tmp_path, youtube_api_key=api_key)),
        base_url="http://localhost",
    )


@pytest.fixture
def youtube_calls(monkeypatch):
    """Replace the YouTube API with a canned reply and record the URLs called."""
    calls: list[str] = []

    def fake_get_json(url: str, api_key: str) -> dict:
        assert api_key == "test-key"
        assert api_key not in url
        calls.append(url)
        return YOUTUBE_REPLY

    monkeypatch.setattr(youtube, "get_json", fake_get_json)
    return calls


def test_startup_creates_database(tmp_path, empty_database):
    settings = Settings(database_url=empty_database, data_dir=tmp_path)
    with (
        TestClient(create_app(settings), base_url="http://localhost"),
        open_db(empty_database) as c,
    ):
        assert applied_names(c) == {migration.name for migration in MIGRATIONS}


def test_health(tmp_path):
    with make_client(tmp_path) as client:
        response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_api_docs_are_served(tmp_path):
    with make_client(tmp_path) as client:
        response = client.get("/api/docs")
    assert response.status_code == 200


def test_channels_lists_active_channels_only(tmp_path):
    with make_client(tmp_path) as client:
        assert client.get("/api/channels").json() == []

        conn = connect(database.URL)
        conn.execute("INSERT INTO channels (name, email_alias) VALUES ('Lore', 'lore@x.test')")
        conn.execute("INSERT INTO channels (name, archived_at) VALUES ('Old', now())")
        conn.commit()
        conn.close()

        response = client.get("/api/channels")
    assert response.json() == [
        {
            "id": 1,
            "name": "Lore",
            "email_alias": "lore@x.test",
            "description": None,
            "email_suggestion": None,
            "avatar_url": None,
            "banner_url": None,
            "archived_at": None,
            "off": False,
            "accounts": [],
            "features": {
                "video_stats": True,
                "stats_history": True,
                "launch_alert": True,
                "studio_metrics": True,
                "money": True,
                "traffic_sources": True,
                "comments_to_answer": True,
                "unread_emails": True,
                "discord_summary": True,
                "search_terms": True,
                "publishing_time": True,
                "release_calendar": True,
                "change_log": True,
                "insights_reach": True,
                "insights_clicks": True,
                "insights_watch": True,
                "insights_best": True,
            },
        }
    ]


def test_create_channel_fetches_youtube_details(tmp_path, youtube_calls):
    with make_client(tmp_path, api_key="test-key") as client:
        response = client.post(
            "/api/channels",
            json={
                "youtube_url": "https://www.youtube.com/@LoreHunter?si=share",
                "tiktok_url": "https://www.tiktok.com/@Lore.Clips",
                "instagram_url": "instagram.com/lore_clips/",
                "email_alias": "lore@example.test",
            },
        )
        listed = client.get("/api/channels").json()

    assert response.status_code == 201
    channel = response.json()
    assert channel["name"] == "Lore Hunter"
    assert channel["description"] == "Stories from Azeroth."
    assert channel["avatar_url"] == "https://yt3.example/avatar.jpg"
    assert channel["banner_url"] == "https://yt3.example/banner"
    assert channel["email_alias"] == "lore@example.test"
    assert channel["accounts"] == [
        {
            "id": 3,
            "platform": "instagram",
            "platform_id": None,
            "handle": "@lore_clips",
            "url": "https://www.instagram.com/lore_clips/",
            "archived_at": None,
            "google": None,
        },
        {
            "id": 2,
            "platform": "tiktok",
            "platform_id": None,
            "handle": "@lore.clips",
            "url": "https://www.tiktok.com/@lore.clips",
            "archived_at": None,
            "google": None,
        },
        {
            "id": 1,
            "platform": "youtube",
            "platform_id": CHANNEL_ID,
            "handle": "@lorehunter",
            "url": "https://www.youtube.com/@lorehunter",
            "archived_at": None,
            "google": {"connected": False},
        },
    ]
    assert listed == [channel]
    assert len(youtube_calls) == 1
    assert "forHandle=%40LoreHunter" in youtube_calls[0]


def test_create_channel_typed_name_wins(tmp_path, youtube_calls):
    with make_client(tmp_path, api_key="test-key") as client:
        response = client.post(
            "/api/channels", json={"name": "  WoW Lore ", "youtube_url": "@lorehunter"}
        )
    assert response.json()["name"] == "WoW Lore"


def test_create_channel_without_youtube_needs_a_name(tmp_path):
    with make_client(tmp_path) as client:
        missing = client.post("/api/channels", json={"tiktok_url": "tiktok.com/@clips"})
        named = client.post(
            "/api/channels", json={"name": "Clips", "tiktok_url": "tiktok.com/@clips"}
        )
    assert missing.status_code == 422
    assert missing.json()["detail"]["field"] == "name"
    assert named.status_code == 201
    assert named.json()["accounts"][0]["platform_id"] is None


def test_create_channel_needs_a_link(tmp_path):
    with make_client(tmp_path) as client:
        response = client.post("/api/channels", json={"name": "Empty", "youtube_url": "  "})
    assert response.status_code == 422
    assert "at least one" in response.json()["detail"]["message"]


def test_create_channel_rejects_wrong_link(tmp_path):
    with make_client(tmp_path) as client:
        response = client.post(
            "/api/channels", json={"name": "X", "tiktok_url": "https://www.youtube.com/@x"}
        )
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "tiktok_url"


def test_create_channel_rejects_bad_email(tmp_path):
    with make_client(tmp_path) as client:
        response = client.post(
            "/api/channels",
            json={"name": "X", "tiktok_url": "tiktok.com/@x", "email_alias": "nope"},
        )
    assert response.json()["detail"]["field"] == "email_alias"


def test_youtube_link_needs_api_key(tmp_path, youtube_calls):
    with make_client(tmp_path) as client:
        response = client.post("/api/channels", json={"youtube_url": "@lorehunter"})
    assert response.status_code == 400
    assert "Settings" in response.json()["detail"]["message"]
    assert youtube_calls == []


def test_unknown_youtube_channel(tmp_path, monkeypatch):
    monkeypatch.setattr(youtube, "get_json", lambda url, api_key: {"items": []})
    with make_client(tmp_path, api_key="test-key") as client:
        response = client.post("/api/channels", json={"youtube_url": "@nobody"})
    assert response.status_code == 422
    assert "No YouTube channel" in response.json()["detail"]["message"]


def test_youtube_api_failure_is_reported(tmp_path, monkeypatch):
    def failing(url, api_key):
        raise youtube.YouTubeError("YouTube API error 403: quota exceeded")

    monkeypatch.setattr(youtube, "get_json", failing)
    with make_client(tmp_path, api_key="test-key") as client:
        response = client.post("/api/channels", json={"youtube_url": "@lorehunter"})
    assert response.status_code == 502
    assert "quota" in response.json()["detail"]["message"]


def test_same_account_cannot_join_two_channels(tmp_path, youtube_calls):
    with make_client(tmp_path, api_key="test-key") as client:
        client.post("/api/channels", json={"youtube_url": "@lorehunter"})
        # Another link to the same channel ID is the same account.
        again = client.post(
            "/api/channels",
            json={"name": "Copy", "youtube_url": f"youtube.com/channel/{CHANNEL_ID}"},
        )
        listed = client.get("/api/channels").json()

    assert again.status_code == 409
    assert "Lore Hunter" in again.json()["detail"]["message"]
    assert [channel["name"] for channel in listed] == ["Lore Hunter"]


def test_same_pending_handle_cannot_join_two_channels(tmp_path):
    with make_client(tmp_path) as client:
        client.post("/api/channels", json={"name": "A", "tiktok_url": "tiktok.com/@clips"})
        again = client.post("/api/channels", json={"name": "B", "tiktok_url": "tiktok.com/@CLIPS"})
        listed = client.get("/api/channels").json()
    assert again.status_code == 409
    assert [channel["name"] for channel in listed] == ["A"]


def test_orphan_account_is_reused_with_its_history(tmp_path, youtube_calls):
    with make_client(tmp_path, api_key="test-key") as client:
        conn = connect(database.URL)
        account_id = conn.execute(
            "INSERT INTO accounts (platform, platform_id) VALUES ('youtube', %s) RETURNING id",
            (CHANNEL_ID,),
        ).fetchone()[0]
        conn.commit()
        conn.close()

        response = client.post("/api/channels", json={"youtube_url": "@lorehunter"})

    assert response.status_code == 201
    conn = connect(database.URL)
    rows = conn.execute("SELECT id, channel_id FROM accounts").fetchall()
    conn.close()
    assert [tuple(row) for row in rows] == [(account_id, response.json()["id"])]


def test_built_interface_is_served_at_root(tmp_path):
    web_dir = tmp_path / "web"
    web_dir.mkdir()
    (web_dir / "index.html").write_text("<title>ViewFlare</title>")
    app = create_app(Settings(database_url=database.URL, data_dir=tmp_path), web_dir=web_dir)
    with TestClient(app, base_url="http://localhost") as client:
        assert "<title>ViewFlare</title>" in client.get("/").text
        assert client.get("/api/health").json()["status"] == "ok"


def test_root_is_404_without_built_interface(tmp_path):
    app = create_app(
        Settings(database_url=database.URL, data_dir=tmp_path), web_dir=tmp_path / "missing"
    )
    with TestClient(app, base_url="http://localhost") as client:
        assert client.get("/").status_code == 404


def test_unknown_api_path_is_json_404_even_with_interface(tmp_path):
    web_dir = tmp_path / "web"
    web_dir.mkdir()
    (web_dir / "index.html").write_text("<title>ViewFlare</title>")
    app = create_app(Settings(database_url=database.URL, data_dir=tmp_path), web_dir=web_dir)
    with TestClient(app, base_url="http://localhost") as client:
        response = client.get("/api/nope")
    assert response.status_code == 404
    assert response.json()["detail"] == "No API endpoint at /api/nope"


def test_account_of_an_archived_channel_says_so(tmp_path):
    with make_client(tmp_path) as client:
        client.post("/api/channels", json={"name": "Old", "tiktok_url": "tiktok.com/@clips"})
        conn = connect(database.URL)
        conn.execute("UPDATE channels SET archived_at = now()")
        conn.commit()
        conn.close()
        again = client.post(
            "/api/channels", json={"name": "New", "tiktok_url": "tiktok.com/@clips"}
        )
    assert again.status_code == 409
    assert "archived channel Old" in again.json()["detail"]["message"]


@pytest.mark.parametrize(
    "email",
    ["nope", "a@b", "a@@b.com", "a b@c.com", "@b.com", "a@.com", "a@b.", "!@!." + "!." * 5000],
)
def test_create_channel_rejects_each_bad_email(tmp_path, email):
    with make_client(tmp_path) as client:
        response = client.post(
            "/api/channels",
            json={"name": "X", "tiktok_url": "tiktok.com/@x", "email_alias": email},
        )
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "email_alias"


def test_create_channel_accepts_a_plain_email(tmp_path):
    with make_client(tmp_path) as client:
        response = client.post(
            "/api/channels",
            json={
                "name": "X",
                "tiktok_url": "tiktok.com/@x",
                "email_alias": "lore@mail.example.com",
            },
        )
    assert response.status_code == 201


FOREIGN_HOSTS = ["evil.example", "evil.example:8000", "localhost.evil.example", ""]


@pytest.mark.parametrize("host", FOREIGN_HOSTS)
def test_a_local_only_app_refuses_a_foreign_host_on_every_api_route(tmp_path, host):
    app = create_app(Settings(database_url=database.URL, data_dir=tmp_path))
    # Read from the schema, so a route added later is covered without editing this test.
    routes = [
        (method.upper(), re.sub(r"\{\w+\}", "1", path))
        for path, operations in app.openapi()["paths"].items()
        for method in operations
        if path.startswith("/api/") and path != "/api/health" and "{path}" not in path
    ]
    routes += [
        ("GET", "/api"),
        ("GET", "/api/nope"),
        ("GET", "/api/docs"),
        ("GET", "/api/openapi.json"),
        ("GET", "/api/google/callback"),
    ]
    assert ("GET", "/api/channels") in routes
    assert ("POST", "/api/videos/refresh") in routes

    with TestClient(app, base_url="http://localhost") as client:
        for method, path in routes:
            response = client.request(method, path, headers={"host": host})
            assert response.status_code == 403, f"{method} {path}"


@pytest.mark.parametrize("host", ["localhost", "localhost:5173", "127.0.0.1:8000", "[::1]:8000"])
def test_a_local_only_app_answers_to_this_computer(tmp_path, host):
    with make_client(tmp_path) as client:
        assert client.get("/api/channels", headers={"host": host}).status_code == 200


def test_health_answers_under_any_host(tmp_path):
    with make_client(tmp_path) as client:
        response = client.get("/api/health", headers={"host": "viewflare:8000"})
    assert response.status_code == 200


def test_google_callback_from_another_site_still_works(tmp_path):
    with make_client(tmp_path) as client:
        response = client.get(
            "/api/google/callback?error=access_denied",
            headers={"sec-fetch-site": "cross-site"},
            follow_redirects=False,
        )
    assert response.status_code == 303


def test_an_app_behind_a_proxy_accepts_its_public_host(tmp_path):
    settings = Settings(
        database_url=database.URL,
        data_dir=tmp_path,
        host="0.0.0.0",
        public_url="https://viewflare.example.com",
        behind_proxy=True,
        accounts=True,
        owner_email="owner@example.com",
        sign_in_client_id="id",
        sign_in_client_secret="secret",
    )
    with TestClient(create_app(settings), base_url="https://viewflare.example.com") as client:
        assert client.get("/api/channels").status_code == 401  # not refused for its host
        assert client.get("/api/auth/session").status_code == 200


def test_a_root_path_does_not_skip_the_host_check(tmp_path):
    app = create_app(Settings(database_url=database.URL, data_dir=tmp_path))
    with TestClient(app, base_url="http://localhost", root_path="/app") as client:
        assert client.get("/app/api/channels").status_code == 200
        response = client.get("/app/api/channels", headers={"host": "evil.example"})
    assert response.status_code == 403


def test_a_youtube_link_adds_an_account_to_a_channel(tmp_path, youtube_calls):
    with make_client(tmp_path, api_key="test-key") as api:
        channel = api.post(
            "/api/channels", json={"name": "A", "tiktok_url": "tiktok.com/@a"}
        ).json()
        response = api.post(f"/api/channels/{channel['id']}/youtube", json={"youtube_url": "@lore"})
        assert response.status_code == 200
        found = response.json()
        assert [a["platform"] for a in found["accounts"]] == ["tiktok", "youtube"]
        assert found["name"] == "A" and found["avatar_url"]

        again = api.post(f"/api/channels/{channel['id']}/youtube", json={"youtube_url": "@lore"})
        assert again.status_code == 409

        other = api.post("/api/channels", json={"name": "B", "tiktok_url": "tiktok.com/@b"}).json()
        taken = api.post(f"/api/channels/{other['id']}/youtube", json={"youtube_url": "@lore"})
        assert taken.status_code == 409
        assert "already belongs to the channel A" in taken.json()["detail"]["message"]
