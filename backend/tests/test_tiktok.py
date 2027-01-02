"""TikTok: signing in, renewing the sign-in, fetching public videos, and staying out of the
YouTube figures. No network: a fake stands in for open.tiktokapis.com."""

import dataclasses
import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import database
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from test_instagram import existing_pages
from test_switch import NOW, add_channel, iso

from viewflare.app import create_app
from viewflare.channels import tiktok
from viewflare.core.config import Settings, load_settings
from viewflare.core.db import connect
from viewflare.core.vault import Vault
from viewflare.jobs import scheduler
from viewflare.platforms import tiktok_api
from viewflare.platforms.tiktok_api import TikTokError

SECRET = "app-secret-value"


def video(video_id: str, days: int = 10, **extra) -> dict:
    return {
        "id": video_id,
        "title": f"Video {video_id}\nsecond line",
        "create_time": int((NOW - timedelta(days=days)).timestamp()),
        "cover_image_url": f"https://cdn.example/{video_id}.jpg",
        "duration": 30,
        "view_count": 500,
        "like_count": 7,
        "comment_count": 2,
        "share_count": 4,
        **extra,
    }


class FakeTikTok:
    """Stands in for every TikTok endpoint. Records the calls."""

    def __init__(self):
        self.calls: list[str] = []
        self.forms: list[dict] = []
        self.user = {"union_id": "u-1", "username": "studio", "display_name": "The Studio"}
        self.scope = ",".join(tiktok_api.SCOPES)
        self.videos = [video("v1", 2), video("v2", 20)]
        self.page_size = 20
        self.issued = 0
        self.access = ""  # the only access token that works
        self.refresh = ""  # the only refresh token that works
        self.errors: dict[str, TikTokError] = {}  # by path

    def tokens(self) -> bytes:
        self.issued += 1
        self.access, self.refresh = f"act.{self.issued}", f"rft.{self.issued}"
        return json.dumps(
            {
                "access_token": self.access,
                "expires_in": 7200,
                "refresh_token": self.refresh,
                "refresh_expires_in": 15_552_000,
                "open_id": f"open-{self.user['union_id']}",
                "scope": self.scope,
                "token_type": "Bearer",
            }
        ).encode()

    def __call__(self, method, url, *, token=None, form=None, body=None) -> bytes:
        parsed = urlparse(url)
        assert parsed.hostname == "open.tiktokapis.com"
        path = parsed.path
        self.calls.append(path)
        if path in self.errors:
            raise self.errors[path]
        if path == "/v2/oauth/token/":
            self.forms.append(form)
            assert form["client_secret"] == SECRET
            if form["grant_type"] == "refresh_token" and form["refresh_token"] != self.refresh:
                raise TikTokError("TikTok error (400, invalid_grant).", 400, "invalid_grant")
            return self.tokens()
        if path == "/v2/oauth/revoke/":
            self.forms.append(form)
            return b"{}"
        if token != self.access:
            raise TikTokError("refused", 401, "access_token_invalid")
        ok = {"code": "ok", "message": "", "log_id": "x"}
        if path == "/v2/user/info/":
            return json.dumps({"data": {"user": self.user}, "error": ok}).encode()
        assert path == "/v2/video/list/" and method == "POST"
        start = body.get("cursor", 0)
        end = start + self.page_size
        page = {"videos": self.videos[start:end], "cursor": end, "has_more": end < len(self.videos)}
        return json.dumps({"data": page, "error": ok}).encode()


@pytest.fixture
def fake(monkeypatch) -> FakeTikTok:
    fake = FakeTikTok()
    monkeypatch.setattr(tiktok_api, "send", fake)
    return fake


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        database_url=database.URL,
        data_dir=tmp_path,
        secret_key=Fernet.generate_key().decode(),
        tiktok_client_key="app-key",
        tiktok_client_secret=SECRET,
        tiktok_redirect_uri="http://localhost:8000/api/tiktok/callback",
    )


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings), base_url="http://localhost") as client:
        yield client


@pytest.fixture
def conn(client, settings):
    conn = connect(settings.database_url)
    yield conn
    conn.close()


def channel_with(conn, name: str = "A", handle: str | None = "@studio") -> int:
    with conn.transaction():
        channel = conn.execute(
            "INSERT INTO channels (name) VALUES (%s) RETURNING id", (name,)
        ).fetchone()[0]
        if handle:
            conn.execute(
                "INSERT INTO accounts (channel_id, platform, handle) VALUES (%s, 'tiktok', %s)",
                (channel, handle),
            )
    return channel


def start(client, channel: int | None = None) -> dict:
    """Ask for the sign-in URL and return its parameters."""
    path = "/api/tiktok/connect" if channel is None else f"/api/channels/{channel}/tiktok/connect"
    response = client.post(path)
    assert response.status_code == 200, response.text
    url = urlparse(response.json()["url"])
    assert f"{url.scheme}://{url.netloc}{url.path}" == tiktok_api.AUTH_URL
    return {key: values[0] for key, values in parse_qs(url.query).items()}


def back(client, state: str, **params) -> str:
    """TikTok sends the browser back; returns where ViewFlare then sends it."""
    response = client.get(
        "/api/tiktok/callback",
        params={"state": state, **(params or {"code": "the-code"})},
        follow_redirects=False,
    )
    assert response.status_code == 303
    return response.headers["location"]


def sign_in(client, channel: int | None = None) -> str:
    return back(client, start(client, channel)["state"])


def rows(conn, sql: str) -> list[dict]:
    return [dict(row) for row in conn.execute(sql)]


def status(client) -> dict:
    accounts = client.get("/api/tiktok").json()["accounts"]
    assert len(accounts) == 1
    return next(iter(accounts.values()))


def expire_access(conn) -> None:
    with conn.transaction():
        conn.execute("UPDATE tiktok_connections SET access_expires_at = 0")


def test_sign_in_asks_for_read_scopes_with_tiktoks_pkce(client, conn, fake, settings):
    channel = channel_with(conn)
    params = start(client, channel)
    assert params["scope"] == "user.info.basic,user.info.profile,video.list"
    assert params["code_challenge_method"] == "S256"
    assert params["redirect_uri"] == settings.tiktok_redirect_uri
    back(client, params["state"])
    verifier = fake.forms[0]["code_verifier"]
    assert 43 <= len(verifier) <= 128
    assert params["code_challenge"] == hashlib.sha256(verifier.encode()).hexdigest()


def test_sign_in_connects_the_linked_account_and_stores_videos(client, conn, fake, settings):
    channel = channel_with(conn)
    assert sign_in(client, channel) == f"/#/settings?tiktok=connected&channel={channel}"
    account = rows(conn, "SELECT * FROM accounts")
    assert [(a["platform_id"], a["handle"], a["url"]) for a in account] == [
        ("u-1", "@studio", "https://www.tiktok.com/@studio")
    ]
    stored = rows(conn, "SELECT * FROM videos ORDER BY platform_id")
    assert [v["title"] for v in stored] == ["Video v1", "Video v2"]
    assert (stored[0]["views"], stored[0]["likes"], stored[0]["comments"]) == (500, 7, 2)
    assert (stored[0]["shares"], stored[0]["duration_seconds"]) == (4, 30)
    assert len(rows(conn, "SELECT * FROM video_snapshots")) == 2
    state = status(client)
    assert state["videos"] == 2 and state["error"] is None and state["synced_at"]
    saved = rows(conn, "SELECT * FROM tiktok_connections")[0]
    assert Vault(settings.secret_key).decrypt(saved["access_token"]) == "act.1"
    assert "act." not in str(saved) and "rft." not in str(saved)


def test_without_a_channel_one_is_created(client, conn, fake):
    location = sign_in(client)
    channel = rows(conn, "SELECT id, name FROM channels")
    assert [c["name"] for c in channel] == ["The Studio"], location
    assert location == f"/#/settings?tiktok=added&channel={channel[0]['id']}"


def test_an_unknown_or_replayed_state_is_refused(client, conn, fake):
    state = start(client, channel_with(conn))["state"]
    assert back(client, "made-up") == "/#/settings?tiktok=expired"
    assert fake.calls == []
    back(client, state)
    calls = len(fake.calls)
    assert back(client, state) == "/#/settings?tiktok=expired"
    assert len(fake.calls) == calls


def test_an_old_state_is_refused(client, conn, fake):
    state = start(client, channel_with(conn))["state"]
    with conn.transaction():
        conn.execute("UPDATE tiktok_oauth_states SET created_at = created_at - 3600")
    assert back(client, state) == "/#/settings?tiktok=expired"
    assert fake.calls == []


def test_a_sign_in_given_up_leaves_nothing(client, conn, fake):
    state = start(client)["state"]
    assert back(client, state, error="access_denied") == "/#/settings?tiktok=denied"
    assert rows(conn, "SELECT * FROM tiktok_oauth_states") == []
    assert rows(conn, "SELECT * FROM channels") == []


def test_a_missing_permission_is_refused_and_revoked(client, conn, fake):
    fake.scope = "user.info.basic"
    assert sign_in(client) == "/#/settings?tiktok=denied"
    assert rows(conn, "SELECT * FROM channels") == []
    assert fake.calls[-1] == "/v2/oauth/revoke/"


def test_another_account_than_the_linked_one_is_refused(client, conn, fake):
    channel = channel_with(conn, handle="@other")
    assert sign_in(client, channel) == "/#/settings?tiktok=wrong_account"
    assert rows(conn, "SELECT * FROM tiktok_connections") == []
    assert rows(conn, "SELECT platform_id FROM accounts") == [{"platform_id": None}]


@pytest.mark.parametrize("new_channel", [False, True])
def test_an_account_already_used_stays_where_it_is(client, conn, fake, new_channel):
    first = channel_with(conn, "A")
    sign_in(client, first)
    second = None if new_channel else channel_with(conn, "B", handle=None)
    fake.user = {**fake.user, "username": "renamed"}  # found by ID, not by name
    revoked = fake.calls.count("/v2/oauth/revoke/")
    assert sign_in(client, second) == "/#/settings?tiktok=in_use"
    assert len(rows(conn, "SELECT * FROM channels")) == (1 if new_channel else 2)
    assert rows(conn, "SELECT channel_id FROM accounts") == [{"channel_id": first}]
    # Revoking could drop the working sign-in of that account.
    assert fake.calls.count("/v2/oauth/revoke/") == revoked


def test_a_pasted_link_finds_the_connected_account(client, conn, fake):
    sign_in(client, channel_with(conn))
    body = {"name": "B", "tiktok_url": "https://www.tiktok.com/@Studio"}
    assert client.post("/api/channels", json=body).status_code == 409


def test_an_old_access_token_is_renewed_and_the_new_refresh_token_saved(
    client, conn, fake, settings
):
    sign_in(client, channel_with(conn))
    vault = Vault(settings.secret_key)
    for issued in (2, 3):  # the second renewal proves the rotated token was kept
        expire_access(conn)
        assert tiktok.sync_all(conn, settings) == []
        saved = rows(conn, "SELECT refresh_token FROM tiktok_connections")[0]
        assert vault.decrypt(saved["refresh_token"]) == f"rft.{issued}"
    assert fake.forms[-1]["refresh_token"] == "rft.2"


def test_the_new_refresh_token_is_kept_when_the_videos_then_fail(client, conn, fake, settings):
    sign_in(client, channel_with(conn))
    expire_access(conn)
    fake.errors["/v2/video/list/"] = TikTokError("TikTok error (500).", 500)
    assert tiktok.sync_all(conn, settings) == ["TikTok error (500)."]
    fake.errors.clear()
    expire_access(conn)
    assert tiktok.sync_all(conn, settings) == []


def test_an_access_token_that_ended_early_is_renewed_once(client, conn, fake, settings):
    sign_in(client, channel_with(conn))
    fake.access = "ended"  # TikTok no longer takes it, although its time is not up
    assert tiktok.sync_all(conn, settings) == []
    assert fake.issued == 2


def test_a_refused_renewal_asks_to_connect_again(client, conn, fake, settings):
    sign_in(client, channel_with(conn))
    fake.refresh = "revoked"
    expire_access(conn)
    assert tiktok.sync_all(conn, settings) == [tiktok.RECONNECT]
    assert status(client)["needs_reconnect"] is True
    calls = len(fake.calls)
    tiktok.sync_all(conn, settings)
    assert len(fake.calls) == calls
    assert status(client)["videos"] == 2
    # Signing in again puts it right.
    sign_in(client, rows(conn, "SELECT id FROM channels")[0]["id"])
    assert status(client)["needs_reconnect"] is False


def test_an_expired_refresh_token_is_not_even_sent(client, conn, fake, settings):
    sign_in(client, channel_with(conn))
    with conn.transaction():
        conn.execute("UPDATE tiktok_connections SET access_expires_at = 0, refresh_expires_at = 0")
    calls = len(fake.calls)
    assert tiktok.sync_all(conn, settings) == [tiktok.RECONNECT]
    assert len(fake.calls) == calls


def test_a_missing_figure_is_unknown_not_zero(client, conn, fake):
    bare = video("v1", view_count=None, share_count=None, like_count=0)
    del bare["comment_count"], bare["cover_image_url"]
    fake.videos = [bare]
    sign_in(client, channel_with(conn))
    stored = rows(conn, "SELECT views, likes, comments, shares, thumbnail_url FROM videos")
    assert stored == [
        {"views": None, "likes": 0, "comments": None, "shares": None, "thumbnail_url": None}
    ]


def test_every_page_is_read_and_a_removed_video_leaves_the_count(client, conn, fake, settings):
    fake.page_size = 1
    fake.videos = [video("v1"), video("v2"), video("v3")]
    sign_in(client, channel_with(conn))
    assert status(client)["videos"] == 3
    fake.videos = fake.videos[:1]
    tiktok.sync_all(conn, settings)
    assert status(client)["videos"] == 1


def test_a_failed_page_removes_nothing(client, conn, fake, settings):
    sign_in(client, channel_with(conn))
    fake.errors["/v2/video/list/"] = TikTokError("x", 429, "rate_limit_exceeded")
    assert tiktok.sync_all(conn, settings) == [tiktok.SLOW_DOWN]
    assert status(client)["videos"] == 2
    assert status(client)["needs_reconnect"] is False


def test_one_failing_account_does_not_stop_the_others(client, conn, fake, settings):
    sign_in(client, channel_with(conn))
    fake.user = {"union_id": "u-2", "username": "second", "display_name": "Second"}
    sign_in(client)
    with conn.transaction():
        conn.execute("UPDATE tiktok_connections SET access_token = 'broken' WHERE account_id = 1")
        conn.execute("UPDATE tiktok_connections SET synced_at = NULL WHERE account_id = 2")
    assert tiktok.sync_all(conn, settings) == [tiktok.RECONNECT]
    assert rows(conn, "SELECT synced_at FROM tiktok_connections WHERE account_id = 2")[0][
        "synced_at"
    ]


def test_the_switches_of_a_channel_apply(client, conn, fake, settings):
    channel = channel_with(conn)
    client.patch(f"/api/channels/{channel}/features", json={"features": {"stats_history": False}})
    sign_in(client, channel)
    assert rows(conn, "SELECT * FROM video_snapshots") == []
    client.patch(f"/api/channels/{channel}/features", json={"features": {"video_stats": False}})
    expire_access(conn)
    calls = len(fake.calls)
    tiktok.sync_all(conn, settings)
    assert len(fake.calls) == calls
    assert status(client)["paused"] is True


def test_the_hourly_job_needs_no_youtube_key(client, conn, fake, settings):
    sign_in(client, channel_with(conn))
    with conn.transaction():
        conn.execute("UPDATE tiktok_connections SET synced_at = NULL")
    scheduler.AutoRefresh(settings.database_url, "", settings).tick()
    assert status(client)["synced_at"]
    assert rows(conn, "SELECT ok FROM job_runs WHERE job = 'tiktok'") == [{"ok": 1}]
    assert not tiktok.is_due(conn, settings, datetime.now(UTC))
    assert tiktok.is_due(conn, settings, datetime.now(UTC) + timedelta(hours=2))


def test_disconnect_revokes_and_keeps_the_videos(client, conn, fake, settings):
    sign_in(client, channel_with(conn))
    account = rows(conn, "SELECT id FROM accounts")[0]["id"]
    response = client.delete(f"/api/accounts/{account}/tiktok")
    assert response.json() == {"connected": False}
    assert fake.forms[-1]["token"] == "act.1"
    assert rows(conn, "SELECT * FROM tiktok_connections") == []
    assert len(rows(conn, "SELECT * FROM videos")) == 2
    calls = len(fake.calls)
    tiktok.sync_all(conn, settings)
    assert len(fake.calls) == calls


def test_disconnect_renews_an_expired_token_to_revoke_it(client, conn, fake):
    sign_in(client, channel_with(conn))
    expire_access(conn)
    account = rows(conn, "SELECT id FROM accounts")[0]["id"]
    client.delete(f"/api/accounts/{account}/tiktok")
    assert fake.forms[-1]["token"] == "act.2"
    assert rows(conn, "SELECT * FROM tiktok_connections") == []


@pytest.mark.parametrize("missing", ["tiktok_client_key", "tiktok_client_secret"])
def test_without_app_keys_nothing_calls_tiktok(fake, settings, missing):
    without = dataclasses.replace(settings, **{missing: ""})
    with TestClient(create_app(without), base_url="http://localhost") as client:
        conn = connect(without.database_url)
        channel = channel_with(conn)
        assert client.get("/api/tiktok").json()["configured"] is False
        assert client.post(f"/api/channels/{channel}/tiktok/connect").status_code == 400
        assert back(client, "made-up") == "/#/settings?tiktok=failed"
        scheduler.AutoRefresh(without.database_url, "", without).tick()
        conn.close()
    assert fake.calls == []


def test_sign_in_is_refused_from_another_page_or_computer(settings, fake):
    with TestClient(create_app(settings), base_url="http://localhost") as client:
        response = client.post("/api/tiktok/connect", headers={"origin": "https://evil.example"})
        assert response.status_code == 403
    exposed = dataclasses.replace(settings, host="0.0.0.0")
    with TestClient(create_app(exposed), base_url="http://localhost") as client:
        assert client.post("/api/tiktok/connect").status_code == 403


def test_the_secret_stays_out_of_errors_and_logs(client, conn, fake, settings, caplog):
    caplog.set_level(logging.DEBUG)
    sign_in(client, channel_with(conn))

    def boom(method, url, **kwargs):
        raise RuntimeError(f"{url} {kwargs}")

    expire_access(conn)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(tiktok_api, "send", boom)
        errors = tiktok.sync_all(conn, settings)
    seen = " ".join([*errors, caplog.text, json.dumps(status(client)), repr(settings)])
    for secret in (SECRET, "act.1", "rft.1"):
        assert secret not in seen


@pytest.mark.parametrize(
    "reply",
    [
        {"error": {"code": "scope_not_authorized", "message": "act.secret"}},
        {"error": "invalid_grant", "error_description": "act.secret"},
    ],
)
def test_an_error_sent_with_a_200_is_read_and_its_text_left_out(monkeypatch, reply):
    monkeypatch.setattr(tiktok_api, "send", lambda *a, **k: json.dumps(reply).encode())
    with pytest.raises(TikTokError) as caught:
        tiktok_api.list_videos("act.secret")
    assert caught.value.needs_reconnect
    assert "secret" not in str(caught.value)


def test_the_client_only_ever_calls_tiktok():
    with pytest.raises(TikTokError):
        tiktok_api.send("GET", "https://elsewhere.example/", token="x")


def test_the_keys_come_from_the_environment():
    found = load_settings({"TIKTOK_CLIENT_KEY": "k", "TIKTOK_CLIENT_SECRET": "s"})
    assert (found.tiktok_client_key, found.tiktok_client_secret) == ("k", "s")
    assert found.tiktok_redirect_uri == "http://localhost:8000/api/tiktok/callback"
    assert "'s'" not in repr(found)


def test_tiktok_videos_change_nothing_on_the_existing_pages(client, conn, fake, settings):
    with conn.transaction():
        channel = add_channel(conn, "A")
        conn.execute(
            "INSERT INTO accounts (channel_id, platform, handle) VALUES (%s, 'tiktok', %s)",
            (channel, "@studio"),
        )
        # A finished YouTube run, so no answer depends on the time of the question.
        conn.execute(
            "INSERT INTO job_runs (job, started_at, finished_at, ok) "
            "VALUES ('videos', %s, %s, true)",
            (iso(NOW), iso(NOW)),
        )

    def pages(ids):
        found = existing_pages(client, ids)
        for one in found["/api/channels"]:
            for account in one["accounts"]:
                if account["platform"] == "tiktok":
                    del account["platform_id"], account["url"]
        return found

    last = conn.execute("SELECT max(id) FROM videos").fetchone()[0]
    ids = [1, last + 1, last + 2]
    before = pages(ids)
    assert before["/api/videos?network=youtube"]["total"] > 0

    fake.videos = [video("t1", 0, view_count=10_000_000), video("t2", 3)]
    sign_in(client, channel)
    assert len(rows(conn, "SELECT * FROM videos WHERE media_type = 'video'")) == 2

    assert pages(ids) == before
