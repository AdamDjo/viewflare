import contextlib
import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import database
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from viewflare.analytics import studio
from viewflare.app import create_app
from viewflare.core.config import Settings, load_settings
from viewflare.core.db import update_lock
from viewflare.core.vault import Vault, VaultError
from viewflare.jobs import worker
from viewflare.platforms import google

KEY = Fernet.generate_key().decode()
CHANNEL = "UC" + "a" * 22
SCOPE = " ".join(google.SCOPES)
REACH_URL = "https://youtubereporting.googleapis.com/v1/media/download/r1"
SOURCE_URL = "https://youtubereporting.googleapis.com/v1/media/download/s1"
CSV = (
    "date,channel_id,video_id,video_thumbnail_impressions,video_thumbnail_impressions_ctr\n"
    f"20261201,{CHANNEL},v1,1000,5.0\n"
    f"20261202,{CHANNEL},v1,3000,9.0\n"
    f"20261201,{CHANNEL},v2,200,0.5\n"
)


class FakeGoogle:
    """Stands in for every Google endpoint. Records calls; never touches the network."""

    def __init__(self):
        self.calls: list[tuple[str, str]] = []
        self.owned = CHANNEL
        self.details: dict = {}  # snippet and brandingSettings of the picked channel
        self.no_channel = False
        self.scope = SCOPE
        self.refresh_token: str | None = "refresh-1"
        self.refresh_fails = False
        self.jobs: list[dict] = []
        self.reports = [
            {"id": "r1", "createTime": "2026-12-03T00:00:00Z", "downloadUrl": REACH_URL}
        ]
        self.csv = CSV
        self.reach_error: Exception | None = None
        self.analytics_rows = [["v1", 312.5, 14, 61.5], ["v2", 80.0, 0, None]]
        # day, format, views, engaged, minutes, percentage, gained, lost, shares
        self.day_rows: list[list] = []
        self.format_rows = [["v1", "shorts", 900], ["v2", "videoOnDemand", 40]]
        self.report_queries: list[dict] = []
        self.launch_rows: list[list] = []  # video, day, views
        self.launch_queries: list[dict] = []
        self.launch_error: Exception | None = None
        self.traffic_rows = [["YT_SEARCH", 600], ["RELATED_VIDEO", 300], ["NOTIFICATION", 100]]
        self.traffic_queries: list[dict] = []
        self.source_reports: list[dict] = []
        self.source_csv = ""
        self.source_error: Exception | None = None

    def __call__(self, method, url, *, token=None, form=None, body=None) -> bytes:
        parsed = urlparse(url)
        name = parsed.path.rsplit("/", 1)[-1] if parsed.path != "/token" else "token"
        self.calls.append((method, name))
        if url.startswith(google.TOKEN_URL):
            if form["grant_type"] == "refresh_token":
                if self.refresh_fails:
                    raise google.GoogleError("Google error 400: bad", 400, "invalid_grant")
                return json.dumps({"access_token": "access-2", "expires_in": 3600}).encode()
            assert form["code"] == "good-code" and form["code_verifier"]
            reply = {"access_token": "access-1", "expires_in": 3600, "scope": self.scope}
            if self.refresh_token:
                reply["refresh_token"] = self.refresh_token
            return json.dumps(reply).encode()
        if url.startswith(google.REVOKE_URL):
            return b"{}"
        assert token, "every other call is signed in"
        if url.startswith(google.CHANNELS_URL):
            if self.no_channel:
                return json.dumps({}).encode()
            uploads = {"relatedPlaylists": {"uploads": "UU-test"}}
            item = {"id": self.owned, "contentDetails": uploads, **self.details}
            return json.dumps({"items": [item]}).encode()
        if url.startswith(google.PLAYLIST_ITEMS_URL):
            return b'{"items": []}'
        if url.startswith(google.ANALYTICS_URL):
            query = parse_qs(parsed.query)
            if query.get("dimensions") == ["insightTrafficSourceType"]:
                self.traffic_queries.append(query)
                return json.dumps({"rows": self.traffic_rows}).encode()
            if query["dimensions"] == ["video,day"]:
                self.launch_queries.append(query)
                if self.launch_error:
                    raise self.launch_error
                first = int(query["startIndex"][0]) - 1
                page = self.launch_rows[first : first + int(query["maxResults"][0])]
                return json.dumps({"rows": page}).encode()
            if query["dimensions"] == ["day,creatorContentType"]:
                self.report_queries.append(query)
                return json.dumps({"rows": self.day_rows}).encode()
            if query["dimensions"] == ["video,creatorContentType"]:
                self.report_queries.append(query)
                return json.dumps({"rows": self.format_rows}).encode()
            assert query["metrics"] == [
                "averageViewDuration,subscribersGained,averageViewPercentage"
            ]
            return json.dumps({"rows": self.analytics_rows}).encode()
        if url == f"{google.REPORTING_URL}/jobs":
            if method == "POST" and body["reportTypeId"] == google.REACH_SOURCE_REPORT:
                self.jobs.append({"id": "job2", "reportTypeId": google.REACH_SOURCE_REPORT})
                return json.dumps(self.jobs[-1]).encode()
            if method == "POST":
                assert body["reportTypeId"] == google.REACH_REPORT
                self.jobs = [{"id": "job1", "reportTypeId": google.REACH_REPORT}]
                return json.dumps(self.jobs[0]).encode()
            return json.dumps({"jobs": self.jobs}).encode()
        if "/jobs/job2/reports" in url:
            if self.source_error:
                raise self.source_error
            return json.dumps({"reports": self.source_reports}).encode()
        if url == SOURCE_URL:
            return self.source_csv.encode()
        if "/reports" in url:
            if self.reach_error:
                raise self.reach_error
            return json.dumps({"reports": self.reports}).encode()
        if url == REACH_URL:
            return self.csv.encode()
        raise AssertionError(f"unexpected call {url}")


@pytest.fixture
def fake_google(monkeypatch):
    fake = FakeGoogle()
    monkeypatch.setattr(google, "send", fake)
    return fake


def settings_for(tmp_path, **overrides) -> Settings:
    values = {
        "database_url": database.URL,
        "data_dir": tmp_path,
        "google_client_id": "client-id",
        "google_client_secret": "client-secret",
        "google_redirect_uri": "http://localhost:8000/api/google/callback",
        "secret_key": KEY,
    }
    return Settings(**(values | overrides))


@pytest.fixture
def client(tmp_path):
    with TestClient(
        create_app(settings_for(tmp_path)), base_url="http://localhost", follow_redirects=False
    ) as client:
        yield client


def seed(tmp_path) -> tuple[int, int]:
    """A channel with its YouTube account and two videos; returns (channel_id, account_id)."""
    conn = database.connect()
    with conn.transaction():
        channel = conn.execute(
            "INSERT INTO channels (name) VALUES ('Lore') RETURNING id"
        ).fetchone()[0]
        account = conn.execute(
            "INSERT INTO accounts (channel_id, platform, platform_id, handle) "
            "VALUES (%s, 'youtube', %s, '@lore') RETURNING id",
            (channel, CHANNEL),
        ).fetchone()[0]
        for video in ("v1", "v2"):
            conn.execute(
                "INSERT INTO videos (account_id, platform_id, title, published_at, synced_at) "
                "VALUES (%s, %s, %s, '2026-11-01T10:00:00Z', '2026-12-05T10:00:00Z')",
                (account, video, f"Video {video}"),
            )
    conn.close()
    return channel, account


def sign_in(client, channel_id) -> str:
    """Click Connect and come back from Google with a good code; returns the redirect."""
    url = client.post(f"/api/channels/{channel_id}/google/connect").json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    response = client.get("/api/google/callback", params={"state": state, "code": "good-code"})
    assert response.status_code == 303
    return response.headers["location"]


def worker_tick(tmp_path) -> None:
    assert worker.Worker(database.APP_URL, settings=settings_for(tmp_path)).tick(refresh=False)


def rows(tmp_path, sql: str):
    conn = database.connect()
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


# --- the key ----------------------------------------------------------------------------


def test_vault_round_trip_and_wrong_key():
    vault = Vault(KEY)
    token = vault.encrypt("secret")
    assert token != "secret" and vault.decrypt(token) == "secret"
    with pytest.raises(VaultError):
        Vault(Fernet.generate_key().decode()).decrypt(token)


def test_a_bad_secret_key_is_refused_at_start():
    with pytest.raises(ValueError, match="VIEWFLARE_SECRET_KEY"):
        load_settings({"VIEWFLARE_SECRET_KEY": "not-a-key"})


def test_google_settings_are_read_but_secrets_never_shown():
    settings = load_settings(
        {"GOOGLE_CLIENT_ID": "id", "GOOGLE_CLIENT_SECRET": "shh", "VIEWFLARE_SECRET_KEY": KEY}
    )
    assert settings.google_configured
    assert settings.google_redirect_uri == "http://localhost:8000/api/google/callback"
    assert "shh" not in repr(settings) and KEY not in repr(settings)


# --- connecting -------------------------------------------------------------------------


def test_connect_asks_for_the_two_read_only_scopes_with_state_and_pkce(client, tmp_path):
    channel, _ = seed(tmp_path)
    url = client.post(f"/api/channels/{channel}/google/connect").json()["url"]
    query = parse_qs(urlparse(url).query)
    assert url.startswith(google.AUTH_URL)
    assert query["scope"] == [SCOPE]
    assert all(scope.endswith(".readonly") for scope in query["scope"][0].split())
    assert query["redirect_uri"] == ["http://localhost:8000/api/google/callback"]
    assert query["code_challenge_method"] == ["S256"] and query["code_challenge"]
    assert len(query["state"][0]) >= 32
    assert "client-secret" not in url


def test_connect_without_setup_says_what_to_add(tmp_path):
    app = create_app(settings_for(tmp_path, google_client_id="", google_client_secret=""))
    with TestClient(app, base_url="http://localhost") as client:
        seed(tmp_path)
        response = client.post("/api/channels/1/google/connect")
    assert response.status_code == 400
    assert "Settings" in response.json()["detail"]["message"]


def empty_channel(tmp_path, name: str = "Empty") -> int:
    conn = database.connect()
    with conn.transaction():
        channel = conn.execute(
            "INSERT INTO channels (name) VALUES (%s) RETURNING id", (name,)
        ).fetchone()[0]
    conn.close()
    return channel


def test_google_adds_a_youtube_account_to_a_channel_without_one(client, fake_google, tmp_path):
    channel = empty_channel(tmp_path)
    fake_google.owned = "UCpicked"
    fake_google.details = PICKED
    assert sign_in(client, channel) == f"/#/settings?google=linked&channel={channel}"
    (found,) = rows(tmp_path, "SELECT * FROM channels")
    assert (found["name"], found["avatar_url"]) == ("Empty", "https://img.example/a.jpg")
    (account,) = rows(tmp_path, "SELECT * FROM accounts")
    assert (account["channel_id"], account["platform_id"]) == (channel, "UCpicked")
    assert rows(tmp_path, "SELECT account_id FROM google_connections")[0][0] == account["id"]


def test_google_will_not_take_an_account_from_another_channel(client, fake_google, tmp_path):
    seed(tmp_path)
    channel = empty_channel(tmp_path)
    fake_google.owned = CHANNEL
    assert sign_in(client, channel) == "/#/settings?google=taken"
    assert rows(tmp_path, "SELECT COUNT(*) FROM accounts")[0][0] == 1
    assert rows(tmp_path, "SELECT * FROM google_connections") == []


def test_a_changed_state_cannot_pick_another_channel(client, fake_google, tmp_path):
    channel = empty_channel(tmp_path)
    other = empty_channel(tmp_path, "Other")
    url = client.post(f"/api/channels/{channel}/google/connect").json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    forged = state.rsplit("~", 1)[0] + f"~{other}"
    response = client.get("/api/google/callback", params={"state": forged, "code": "good-code"})
    assert response.headers["location"] == "/#/settings?google=expired"
    assert rows(tmp_path, "SELECT * FROM accounts") == []


def test_callback_stores_tokens_and_worker_fetches_studio_metrics(client, fake_google, tmp_path):
    channel, account = seed(tmp_path)
    assert sign_in(client, channel) == "/#/settings?google=connected"

    (stored,) = rows(tmp_path, "SELECT * FROM google_connections")
    assert stored["account_id"] == account
    for column in ("refresh_token", "access_token"):
        assert stored[column] not in ("refresh-1", "access-1")
        assert "refresh-1" not in stored[column] and "access-1" not in stored[column]
    assert Vault(KEY).decrypt(stored["refresh_token"]) == "refresh-1"
    assert stored["studio_error"] is None and stored["studio_synced_at"] is None
    assert stored["first_sync_at"] is not None
    assert fake_google.calls == [("POST", "token"), ("GET", "channels")]
    state = client.get("/api/channels").json()[0]["accounts"][0]["google"]
    assert state["connected"] and state["sync_pending"]

    worker_tick(tmp_path)
    assert rows(tmp_path, "SELECT first_sync_at FROM google_connections")[0][0] is None
    state = client.get("/api/channels").json()[0]["accounts"][0]["google"]
    assert not state["sync_pending"] and state["synced_at"]

    body = client.get("/api/videos").json()
    by_id = {video["platform_id"]: video["studio"] for video in body["videos"]}
    # 1000 impressions at 5% + 3000 at 9% = 320 clicks out of 4000.
    assert by_id["v1"] == {
        "ctr": pytest.approx(0.08),
        "impressions": 4000,
        "avg_view_seconds": 312.5,
        "avg_view_percentage": 61.5,
        "subscribers_gained": 14,
    }
    assert by_id["v2"]["ctr"] == pytest.approx(0.005)
    channels = client.get("/api/channels").json()
    assert channels[0]["accounts"][0]["google"]["connected"] is True


def test_the_worker_finishes_multiple_first_syncs_in_order(client, fake_google, tmp_path):
    first, _ = seed(tmp_path)
    sign_in(client, first)
    fake_google.owned = "UC" + "b" * 22
    with database.connect() as conn:
        second = conn.execute("INSERT INTO channels (name) VALUES ('Second') RETURNING id")
        second = second.fetchone()[0]
        conn.execute(
            "INSERT INTO accounts (channel_id, platform, platform_id) VALUES (%s, 'youtube', %s)",
            (second, fake_google.owned),
        )
    sign_in(client, second)

    with database.connect() as conn, update_lock(conn):
        worker_tick(tmp_path)
    assert (
        rows(tmp_path, "SELECT count(*) FROM google_connections WHERE first_sync_at IS NOT NULL")[
            0
        ][0]
        == 2
    )

    worker_tick(tmp_path)
    assert (
        rows(tmp_path, "SELECT first_sync_at FROM google_connections ORDER BY account_id")[0][0]
        is None
    )
    worker_tick(tmp_path)
    assert all(
        row["first_sync_at"] is None
        for row in rows(tmp_path, "SELECT first_sync_at FROM google_connections")
    )


def test_a_first_sync_error_is_visible_separately_and_retried(client, fake_google, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    message = "Can't reach Google (URLError)."

    def failing(method, url, **kwargs):
        if url.startswith(google.ANALYTICS_URL):
            raise google.GoogleError(message)
        return fake_google(method, url, **kwargs)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(google, "send", failing)
        worker_tick(tmp_path)
    state = client.get("/api/channels").json()[0]["accounts"][0]["google"]
    assert state["sync_pending"] and state["sync_error"] == message
    assert state["connected"] and not state["needs_reconnect"]
    assert client.get("/api/connections").json()["google"]["state"] == "ready"

    with database.connect() as conn:
        conn.execute("UPDATE google_connections SET first_sync_at = now()")
    worker_tick(tmp_path)
    state = client.get("/api/channels").json()[0]["accounts"][0]["google"]
    assert not state["sync_pending"] and state["sync_error"] is None


def test_the_state_works_once_only(client, fake_google, tmp_path):
    channel, _ = seed(tmp_path)
    url = client.post(f"/api/channels/{channel}/google/connect").json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    params = {"state": state, "code": "good-code"}
    assert (
        client.get("/api/google/callback", params=params).headers["location"].endswith("connected")
    )
    again = client.get("/api/google/callback", params=params)
    assert again.headers["location"] == "/#/settings?google=expired"


def test_an_unknown_state_is_refused_without_calling_google(client, fake_google, tmp_path):
    seed(tmp_path)
    response = client.get("/api/google/callback", params={"state": "forged", "code": "good-code"})
    assert response.headers["location"] == "/#/settings?google=expired"
    assert fake_google.calls == []
    assert rows(tmp_path, "SELECT * FROM google_connections") == []


def test_an_old_state_expires(client, fake_google, tmp_path):
    channel, _ = seed(tmp_path)
    url = client.post(f"/api/channels/{channel}/google/connect").json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    conn = database.connect()
    with conn.transaction():
        conn.execute("UPDATE google_oauth_states SET created_at = created_at - 3600")
    conn.close()
    response = client.get("/api/google/callback", params={"state": state, "code": "good-code"})
    assert response.headers["location"] == "/#/settings?google=expired"


def test_refusing_on_the_consent_screen_stores_nothing(client, fake_google, tmp_path):
    channel, _ = seed(tmp_path)
    url = client.post(f"/api/channels/{channel}/google/connect").json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    response = client.get("/api/google/callback", params={"state": state, "error": "access_denied"})
    assert response.headers["location"] == "/#/settings?google=blocked"
    assert rows(tmp_path, "SELECT * FROM google_oauth_states") == []


def test_other_google_errors_end_as_denied(client, fake_google, tmp_path):
    seed(tmp_path)
    response = client.get("/api/google/callback", params={"error": "server_error"})
    assert response.headers["location"] == "/#/settings?google=denied"


def test_callback_text_from_the_address_never_reaches_the_page(client, fake_google, tmp_path):
    seed(tmp_path)
    response = client.get("/api/google/callback", params={"error": "<script>alert(1)</script>"})
    assert response.headers["location"] == "/#/settings?google=denied"


def test_a_missing_scope_is_refused(client, fake_google, tmp_path):
    channel, _ = seed(tmp_path)
    fake_google.scope = google.SCOPES[0]
    assert sign_in(client, channel).endswith("google=denied")
    assert rows(tmp_path, "SELECT * FROM google_connections") == []


def test_the_wrong_google_account_is_refused_and_revoked(client, fake_google, tmp_path):
    channel, _ = seed(tmp_path)
    fake_google.owned = "UC" + "z" * 22
    assert sign_in(client, channel).endswith("google=wrong_channel")
    assert rows(tmp_path, "SELECT * FROM google_connections") == []
    assert ("POST", "revoke") in fake_google.calls


# --- refresh ----------------------------------------------------------------------------


def expire_access_token(tmp_path):
    conn = database.connect()
    with conn.transaction():
        conn.execute("UPDATE google_connections SET access_expires_at = 0")
    conn.close()


def test_an_expired_access_token_is_refreshed_and_stored_encrypted(client, fake_google, tmp_path):
    channel, account = seed(tmp_path)
    sign_in(client, channel)
    expire_access_token(tmp_path)
    fake_google.calls.clear()

    conn = database.connect()
    assert studio.sync_all(conn, settings_for(tmp_path), force=True) == []
    (stored,) = conn.execute("SELECT * FROM google_connections").fetchall()
    conn.close()
    assert ("POST", "token") in fake_google.calls
    assert Vault(KEY).decrypt(stored["access_token"]) == "access-2"
    assert stored["access_expires_at"] > 0


def test_a_revoked_connection_asks_to_connect_again(client, fake_google, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    expire_access_token(tmp_path)
    fake_google.refresh_fails = True

    conn = database.connect()
    errors = studio.sync_all(conn, settings_for(tmp_path), force=True)
    conn.close()
    assert errors == ["Google no longer accepts this connection. Connect again."]
    state = client.get("/api/channels").json()[0]["accounts"][0]["google"]
    assert state["needs_reconnect"] is True
    # No more calls to Google until the user connects again.
    fake_google.calls.clear()
    conn = database.connect()
    assert studio.sync_all(conn, settings_for(tmp_path), force=True) == []
    conn.close()
    assert fake_google.calls == []


def test_sync_is_throttled_but_a_forced_one_runs(client, fake_google, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    worker_tick(tmp_path)
    fake_google.calls.clear()
    conn = database.connect()
    studio.sync_all(conn, settings_for(tmp_path))
    assert fake_google.calls == []
    studio.sync_all(conn, settings_for(tmp_path), force=True)
    conn.close()
    assert fake_google.calls


def test_a_channel_with_studio_metrics_off_is_never_called(client, fake_google, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    client.patch(f"/api/channels/{channel}/features", json={"features": {"studio_metrics": False}})
    fake_google.calls.clear()
    conn = database.connect()
    studio.sync_all(conn, settings_for(tmp_path), force=True)
    conn.close()
    assert fake_google.calls == []


def test_a_failing_google_call_is_kept_on_the_connection(client, fake_google, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)

    def broken(*args, **kwargs):
        raise google.GoogleError("Can't reach Google (URLError).")

    google.send, original = broken, google.send
    try:
        conn = database.connect()
        assert studio.sync_all(conn, settings_for(tmp_path), force=True) == [
            "Can't reach Google (URLError)."
        ]
        conn.close()
    finally:
        google.send = original
    assert client.get("/api/channels").json()[0]["accounts"][0]["google"]["error"]


# --- reach data -------------------------------------------------------------------------


def test_the_click_through_rate_accepts_ratios_too(client, fake_google, tmp_path):
    channel, _ = seed(tmp_path)
    fake_google.csv = CSV.replace("5.0", "0.05").replace("9.0", "0.09").replace("0.5", "0.005")
    sign_in(client, channel)
    worker_tick(tmp_path)
    body = client.get("/api/videos").json()
    by_id = {video["platform_id"]: video["studio"] for video in body["videos"]}
    assert by_id["v1"]["ctr"] == pytest.approx(0.08)
    assert by_id["v2"]["ctr"] == pytest.approx(0.005)


def test_reports_are_downloaded_once(client, fake_google, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    worker_tick(tmp_path)
    fake_google.calls.clear()
    conn = database.connect()
    studio.sync_all(conn, settings_for(tmp_path), force=True)
    conn.close()
    assert ("GET", "r1") in fake_google.calls  # listed again after reach_after, not stored twice
    assert rows(tmp_path, "SELECT count(*) AS n FROM video_reach_days")[0]["n"] == 3


def test_a_gone_reporting_job_is_recreated_without_losing_past_reach(client, fake_google, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    worker_tick(tmp_path)
    fake_google.reach_error = google.GoogleError("Not found", 404)
    fake_google.jobs = [job for job in fake_google.jobs if job["id"] != "job1"]
    with database.connect() as conn:
        assert studio.sync_all(conn, settings_for(tmp_path), force=True) == []
        query = "SELECT reporting_job_id, reach_after FROM google_connections"
        assert tuple(conn.execute(query).fetchone()) == (None, None)
        assert conn.execute("SELECT count(*) FROM video_reach_days").fetchone()[0] == 3
        conn.execute("UPDATE google_connections SET reporting_again_at = now()")
    fake_google.reach_error = None
    fake_google.calls.clear()
    worker_tick(tmp_path)
    assert ("POST", "jobs") in fake_google.calls
    assert rows(tmp_path, "SELECT reporting_job_id FROM google_connections")[0][0] == "job1"


def test_reporting_forbidden_is_distinct_from_a_quota_delay(client, fake_google, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    fake_google.reach_error = google.GoogleError("API disabled", 403)
    worker_tick(tmp_path)
    state = client.get("/api/channels").json()[0]["accounts"][0]["google"]
    assert state["reporting_error"] and "Reporting API" in state["reporting_error"]
    assert not state["reporting_pending"] and not state["sync_pending"]
    assert state["connected"] and state["synced_at"] and not state["needs_reconnect"]
    body = client.get("/api/videos").json()
    assert body["videos"][0]["studio"]["avg_view_seconds"] is not None


def test_the_token_only_goes_to_the_reporting_host():
    with pytest.raises(google.GoogleError):
        google.download_report("token", "https://evil.example/report")
    with pytest.raises(google.GoogleError):
        google.download_report("token", "http://youtubereporting.googleapis.com/v1/x")


def test_calls_that_are_not_https_are_refused():
    with pytest.raises(google.GoogleError):
        google.send("GET", "http://www.googleapis.com/x")


# --- disconnecting ----------------------------------------------------------------------


def test_disconnect_revokes_and_deletes_what_google_gave(client, fake_google, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    response = client.delete(f"/api/channels/{channel}/google")
    assert response.status_code == 200
    assert ("POST", "revoke") in fake_google.calls
    for table in ("google_connections", "video_reach_days", "video_studio_stats"):
        assert rows(tmp_path, f"SELECT * FROM {table}") == []
    video = client.get("/api/videos").json()["videos"][0]
    assert video["studio"] is None


def test_the_hourly_refresh_also_syncs_studio_metrics(client, fake_google, tmp_path, monkeypatch):
    from viewflare.content import videos
    from viewflare.jobs import scheduler

    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    fake_google.calls.clear()
    conn = database.connect()
    with conn.transaction():
        conn.execute("UPDATE google_connections SET studio_synced_at = '2020-01-01T00:00:00Z'")
    monkeypatch.setattr(videos, "refresh_youtube_videos", lambda conn, key: videos.RefreshResult())
    assert scheduler.run_once(conn, "test-key", settings_for(tmp_path)) is True
    conn.close()
    assert ("GET", "reports") in fake_google.calls


def test_other_web_pages_and_rebound_hosts_cannot_change_connections(client, tmp_path):
    channel, _ = seed(tmp_path)
    url = f"/api/channels/{channel}/google/connect"
    evil = {"Origin": "https://evil.example"}
    assert client.post(url, headers=evil).status_code == 403
    assert client.post(url, headers={"Host": "evil.example"}).status_code == 403
    response = client.delete(f"/api/channels/{channel}/google", headers=evil)
    assert response.status_code == 403
    assert client.post(url, headers={"Origin": "http://localhost"}).status_code == 200


def test_pending_sign_ins_are_capped(client, tmp_path):
    channel, _ = seed(tmp_path)
    for _ in range(studio.MAX_PENDING_STATES + 10):
        client.post(f"/api/channels/{channel}/google/connect")
    count = rows(tmp_path, "SELECT count(*) AS n FROM google_oauth_states")[0]["n"]
    assert count == studio.MAX_PENDING_STATES


def test_a_redirect_is_never_followed():
    assert google._NoRedirect().redirect_request() is None


def test_tokens_are_revoked_when_the_scopes_are_incomplete(client, fake_google, tmp_path):
    channel, _ = seed(tmp_path)
    fake_google.scope = google.SCOPES[0]
    sign_in(client, channel)
    assert ("POST", "revoke") in fake_google.calls


# --- adding a channel with Google ---------------------------------------------------------

PICKED = {
    "snippet": {
        "title": "Picked Channel",
        "description": "About it",
        "customUrl": "@picked",
        "thumbnails": {"high": {"url": "https://img.example/a.jpg"}},
    },
    "brandingSettings": {"image": {"bannerExternalUrl": "https://img.example/b.jpg"}},
}


def sign_in_new(client) -> str:
    url = client.post("/api/google/connect").json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    response = client.get("/api/google/callback", params={"state": state, "code": "good-code"})
    assert response.status_code == 303
    return response.headers["location"]


def test_the_new_channel_state_remembers_its_intent(client, tmp_path):
    seed(tmp_path)
    channel, _ = 1, 1
    new_url = client.post("/api/google/connect").json()["url"]
    old_url = client.post(f"/api/channels/{channel}/google/connect").json()["url"]
    found = {
        row["intent"]: row["account_id"]
        for row in rows(tmp_path, "SELECT intent, account_id FROM google_oauth_states")
    }
    assert found == {"new": None, "account": 1}
    assert parse_qs(urlparse(new_url).query)["code_challenge_method"] == ["S256"]
    assert old_url != new_url


def test_google_pick_creates_the_channel_account_and_connection(client, fake_google, tmp_path):
    fake_google.owned = "UCpicked"
    fake_google.details = PICKED
    assert sign_in_new(client).startswith("/#/settings?google=added&channel=")
    channel = rows(tmp_path, "SELECT * FROM channels")[0]
    assert (channel["name"], channel["description"]) == ("Picked Channel", "About it")
    assert channel["avatar_url"] == "https://img.example/a.jpg"
    assert channel["banner_url"] == "https://img.example/b.jpg"
    account = rows(tmp_path, "SELECT * FROM accounts")[0]
    assert (account["platform_id"], account["handle"]) == ("UCpicked", "@picked")
    assert account["url"] == "https://www.youtube.com/@picked"
    assert rows(tmp_path, "SELECT account_id FROM google_connections")[0][0] == account["id"]
    assert rows(tmp_path, "SELECT * FROM google_oauth_states") == []  # single use


def test_google_pick_matches_an_existing_account_by_id(client, fake_google, tmp_path):
    channel, account = seed(tmp_path)  # CHANNEL is known, with videos
    fake_google.owned = CHANNEL
    fake_google.details = {"snippet": {"title": "A different name"}}
    assert sign_in_new(client) == "/#/settings?google=connected"
    assert len(rows(tmp_path, "SELECT * FROM channels")) == 1
    assert len(rows(tmp_path, "SELECT * FROM accounts")) == 1
    assert rows(tmp_path, "SELECT account_id FROM google_connections")[0][0] == account
    assert rows(tmp_path, "SELECT COUNT(*) FROM videos")[0][0] == 2  # history kept
    assert rows(tmp_path, "SELECT name FROM channels")[0][0] != "A different name"


def test_google_pick_of_an_archived_channel_connects_without_restoring(
    client, fake_google, tmp_path
):
    channel, account = seed(tmp_path)
    conn = database.connect()
    with conn.transaction():
        conn.execute("UPDATE channels SET archived_at = '2026-01-01' WHERE id = %s", (channel,))
    conn.close()
    fake_google.owned = CHANNEL
    assert sign_in_new(client) == "/#/settings?google=archived"
    assert rows(tmp_path, "SELECT archived_at FROM channels")[0][0] == "2026-01-01T00:00:00Z"
    assert len(rows(tmp_path, "SELECT * FROM channels")) == 1
    assert rows(tmp_path, "SELECT account_id FROM google_connections")[0][0] == account


def test_google_pick_reuses_an_account_without_a_channel(client, fake_google, tmp_path):
    seed(tmp_path)
    conn = database.connect()
    with conn.transaction():
        conn.execute("UPDATE accounts SET channel_id = NULL")
        conn.execute("DELETE FROM channels")
    conn.close()
    fake_google.details = PICKED
    assert sign_in_new(client).startswith("/#/settings?google=added&channel=")
    assert len(rows(tmp_path, "SELECT * FROM accounts")) == 1
    assert rows(tmp_path, "SELECT COUNT(*) FROM videos")[0][0] == 2


def test_a_google_account_without_a_channel_adds_nothing(client, fake_google, tmp_path):
    fake_google.no_channel = True
    assert sign_in_new(client) == "/#/settings?google=no_channel"
    assert rows(tmp_path, "SELECT * FROM channels") == []
    assert rows(tmp_path, "SELECT * FROM google_connections") == []
    assert ("POST", "revoke") in fake_google.calls


def test_a_refused_permission_adds_no_channel(client, fake_google, tmp_path):
    fake_google.scope = google.SCOPES[0]
    fake_google.details = PICKED
    assert sign_in_new(client).endswith("google=denied")
    assert rows(tmp_path, "SELECT * FROM channels") == []


def test_adding_with_google_needs_google_to_be_set_up(tmp_path):
    app = create_app(settings_for(tmp_path, google_client_id="", google_client_secret=""))
    with TestClient(app, base_url="http://localhost") as client:
        answer = client.post("/api/google/connect")
    assert answer.status_code == 400 and "Settings" in answer.json()["detail"]["message"]


def test_adding_with_google_checks_the_origin_and_host(client):
    for headers in ({"Origin": "http://evil.example"}, {"Host": "evil.example"}):
        assert client.post("/api/google/connect", headers=headers).status_code == 403


def test_pending_new_channel_sign_ins_are_capped(client):
    for _ in range(studio.MAX_PENDING_STATES + 5):
        client.post("/api/google/connect")
    assert rows_count(client) <= studio.MAX_PENDING_STATES


def rows_count(client) -> int:
    conn = database.connect()
    return conn.execute("SELECT COUNT(*) FROM google_oauth_states").fetchone()[0]


# --- access withdrawn at Google --------------------------------------------------------------


def connected_and_withdrawn(client, fake_google, tmp_path) -> int:
    """A connected channel whose access was then withdrawn on Google's side."""
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    expire_access_token(tmp_path)
    fake_google.refresh_fails = True
    with contextlib.closing(database.connect()) as conn:
        studio.sync_all(conn, settings_for(tmp_path), force=True)
    return channel


def erase_after(tmp_path, days: float) -> None:
    job = worker.Worker(database.APP_URL, "", settings_for(tmp_path))
    job.erase(datetime.now(UTC) + timedelta(days=days))


def private_rows(tmp_path) -> tuple[int, int]:
    return (
        len(rows(tmp_path, "SELECT * FROM google_connections")),
        len(rows(tmp_path, "SELECT * FROM video_studio_stats")),
    )


def fill_figures() -> None:
    with contextlib.closing(database.connect()) as conn:
        conn.execute(
            "INSERT INTO video_studio_stats (video_id, ctr, updated_at) "
            "SELECT id, 0.1, now() FROM videos ON CONFLICT DO NOTHING"
        )


@pytest.mark.parametrize(("days", "kept"), [(6, True), (8, False)])
def test_figures_of_a_withdrawn_access_are_erased_after_7_days(
    client, fake_google, tmp_path, days, kept
):
    connected_and_withdrawn(client, fake_google, tmp_path)
    fill_figures()
    state = client.get("/api/channels").json()[0]["accounts"][0]["google"]
    erase_on = datetime.fromisoformat(state["erase_on"])
    assert timedelta(days=6, hours=23) < erase_on - datetime.now(UTC) <= timedelta(days=7)

    erase_after(tmp_path, days)

    assert private_rows(tmp_path) == ((1, 2) if kept else (0, 0))
    logged = rows(tmp_path, "SELECT kind, outcome FROM erasure_log")
    assert [tuple(row) for row in logged] == ([] if kept else [("figures", "erased")])


def test_connecting_again_on_day_6_keeps_the_figures(client, fake_google, tmp_path):
    channel = connected_and_withdrawn(client, fake_google, tmp_path)
    fill_figures()
    erase_after(tmp_path, 6)
    fake_google.refresh_fails = False
    sign_in(client, channel)

    erase_after(tmp_path, 8)

    assert private_rows(tmp_path)[0] == 1
    assert private_rows(tmp_path)[1] > 0
    state = client.get("/api/channels").json()[0]["accounts"][0]["google"]
    assert (state["needs_reconnect"], state["erase_on"]) == (False, None)


@pytest.mark.parametrize(
    "error",
    [
        google.GoogleError("Can't reach Google (URLError)."),
        google.GoogleError("Google error 503", 503),
        google.GoogleError("Google error 401: bad client", 401, "invalid_client"),
    ],
)
def test_a_passing_error_never_starts_the_7_days(client, fake_google, tmp_path, error, monkeypatch):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    expire_access_token(tmp_path)

    def failing(*_args):
        raise error

    monkeypatch.setattr(google, "refresh", failing)
    with contextlib.closing(database.connect()) as conn:
        studio.sync_all(conn, settings_for(tmp_path), force=True)
        studio.confirm_withdrawals(conn, settings_for(tmp_path))
    erase_after(tmp_path, 30)

    assert rows(tmp_path, "SELECT withdrawn_at FROM google_connections")[0][0] is None


def test_a_rejected_access_token_is_checked_for_a_withdrawal(client, fake_google, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    # What a call for figures leaves when Google rejects the token it was still given.
    with contextlib.closing(database.connect()) as conn:
        conn.execute("UPDATE google_connections SET needs_reconnect = true")
    erase_after(tmp_path, 0)
    assert rows(tmp_path, "SELECT withdrawn_at FROM google_connections")[0][0] is None

    fake_google.refresh_fails = True
    erase_after(tmp_path, 0)

    assert rows(tmp_path, "SELECT withdrawn_at FROM google_connections")[0][0] is not None


@pytest.mark.parametrize(
    "hidden",
    ["UPDATE channels SET archived_at = now()", "UPDATE users SET is_active = false"],
)
def test_a_withdrawal_is_found_without_any_sync(client, fake_google, tmp_path, hidden):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    # An archived channel is never synced, nor is a removed guest updated.
    with contextlib.closing(database.connect()) as conn:
        conn.execute(hidden)
    fake_google.refresh_fails = True

    erase_after(tmp_path, 0)

    assert rows(tmp_path, "SELECT withdrawn_at FROM google_connections")[0][0] is not None
    erase_after(tmp_path, 8)
    assert private_rows(tmp_path)[0] == 0
