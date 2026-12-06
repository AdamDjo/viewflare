"""Google and the mailbox set up from Settings: key file, stored secrets, .env priority."""

import json
import os
import sqlite3
import stat

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from viewflare import connections, emails, scheduler
from viewflare.app import create_app
from viewflare.config import Settings
from viewflare.db import connect, init_db
from viewflare.vault import KEY_FILE_NAME, Vault, VaultError, load_or_create_key

# Built at runtime so secret scanners do not mistake test values for real ones.
PASSWORD = "p" * 14
CLIENT_SECRET = "s" * 24
CLIENT_ID = "123-abc.apps.googleusercontent.com"
REDIRECT = "http://localhost:8000/api/google/callback"
ENV_KEY = Fernet.generate_key().decode()


def client_file(**web) -> bytes:
    web = {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET, **web}
    return json.dumps({"web": web}).encode()


@pytest.fixture
def check(monkeypatch):
    """Replaces the mailbox test: records the calls, fails when `fail` is set."""
    calls: list[tuple] = []
    state = {"fail": None}

    def fake(host, port, user, password, client_class=None):
        calls.append((host, port, user, password))
        if state["fail"]:
            raise emails.EmailError(state["fail"])

    monkeypatch.setattr(emails, "check_mailbox", fake)
    fake.calls, fake.state = calls, state
    return fake


@pytest.fixture(autouse=True)
def no_cooldown(monkeypatch):
    from viewflare import app as app_module

    monkeypatch.setattr(app_module, "KEY_TEST_COOLDOWN_SECONDS", 0)


def make_client(tmp_path, **overrides):
    settings = Settings(db_path=tmp_path / "data" / "viewflare.db", **overrides)
    return TestClient(create_app(settings), base_url="http://localhost")


@pytest.fixture
def client(tmp_path):
    with make_client(tmp_path, google_redirect_uri=REDIRECT) as client:
        yield client


# --- the secret key ----------------------------------------------------------------------


def test_key_is_created_once_and_reused(tmp_path):
    first = load_or_create_key(tmp_path)
    assert (tmp_path / KEY_FILE_NAME).exists()
    Vault(first)  # a valid Fernet key
    assert load_or_create_key(tmp_path) == first


def test_key_file_is_private_where_the_os_allows(tmp_path):
    load_or_create_key(tmp_path)
    if os.name == "posix":
        assert stat.S_IMODE((tmp_path / KEY_FILE_NAME).stat().st_mode) == 0o600


def test_an_invalid_key_file_is_an_error_not_a_new_key(tmp_path):
    (tmp_path / KEY_FILE_NAME).write_text("garbage")
    with pytest.raises(VaultError):
        load_or_create_key(tmp_path)
    assert (tmp_path / KEY_FILE_NAME).read_text() == "garbage"


def test_app_creates_the_key_next_to_the_database(tmp_path):
    with make_client(tmp_path):
        pass
    assert (tmp_path / "data" / KEY_FILE_NAME).exists()


def test_env_key_wins_and_no_file_is_created(tmp_path):
    with make_client(tmp_path, secret_key=ENV_KEY) as client:
        client.put("/api/connections/google", json={"client_id": "a", "client_secret": "b"})
    assert not (tmp_path / "data" / KEY_FILE_NAME).exists()
    conn = connect(tmp_path / "data" / "viewflare.db")
    stored = conn.execute("SELECT value FROM app_settings WHERE key = 'google_client_secret'")
    assert Vault(ENV_KEY).decrypt(stored.fetchone()[0]) == "b"


def test_a_restart_keeps_the_saved_values(tmp_path):
    with make_client(tmp_path) as client:
        client.put("/api/connections/google", json={"client_id": "a", "client_secret": "b"})
    with make_client(tmp_path) as client:
        google = client.get("/api/connections").json()["google"]
    assert google["state"] == "ready" and google["client_id"] == "a"


# --- stored values ----------------------------------------------------------------------


def test_secrets_are_encrypted_in_the_database(client, tmp_path):
    client.put(
        "/api/connections/google", json={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}
    )
    rows = dict(
        sqlite3.connect(tmp_path / "data" / "viewflare.db").execute(
            "SELECT key, value FROM app_settings"
        )
    )
    assert rows["google_client_id"] == CLIENT_ID  # not a secret
    assert CLIENT_SECRET not in rows["google_client_secret"]


def test_no_api_answer_holds_a_secret(client, check):
    answers = [
        client.put(
            "/api/connections/google",
            json={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET},
        ),
        client.post(
            "/api/connections/mailbox",
            json={"user": "me@hostinger.com", "password": PASSWORD},
        ),
        client.get("/api/connections"),
    ]
    for answer in answers:
        assert CLIENT_SECRET not in answer.text and PASSWORD not in answer.text
    body = answers[-1].json()
    assert body["google"]["secret_set"] is True and body["mailbox"]["password_set"] is True
    assert "client_secret" not in body["google"] and "password" not in body["mailbox"]


def test_a_rejected_form_does_not_echo_the_password(client):
    answer = client.post(
        "/api/connections/mailbox", json={"user": ["not", "text"], "password": PASSWORD}
    )
    assert answer.status_code == 422 and PASSWORD not in answer.text


def test_nothing_set_up_by_default(client):
    body = client.get("/api/connections").json()
    assert body["google"]["state"] == "not_set_up" and body["google"]["source"] is None
    assert body["mailbox"]["state"] == "not_set_up"
    assert body["google"]["redirect_uri"] == REDIRECT


def test_saved_values_are_used_without_a_restart(tmp_path):
    with make_client(tmp_path) as client:
        client.put("/api/connections/google", json={"client_id": "a", "client_secret": "b"})
        conn = connect(tmp_path / "data" / "viewflare.db")
        settings = connections.effective(conn, client.app.state.settings)
    assert settings.google_configured and settings.google_client_id == "a"


def test_env_values_win_over_saved_ones(tmp_path):
    settings = Settings(
        db_path=tmp_path / "viewflare.db",
        secret_key=ENV_KEY,
        google_client_id="env-id",
        google_client_secret="env-secret",
    )
    init_db(settings.db_path)
    conn = connect(settings.db_path)
    connections.save(conn, settings, {"google_client_id": "x", "google_client_secret": "y"})
    now = connections.effective(conn, settings)
    assert (now.google_client_id, now.google_client_secret) == ("env-id", "env-secret")
    assert connections.status(conn, settings)["google"]["source"] == "env"


def test_values_set_in_env_cannot_be_changed_from_the_app(tmp_path, check):
    env = {
        "google_client_id": "env-id",
        "google_client_secret": "env-secret",
        "imap_host": "h",
        "imap_user": "u",
        "imap_password": PASSWORD,
    }
    with make_client(tmp_path, **env) as client:
        assert (
            client.put(
                "/api/connections/google", json={"client_id": "a", "client_secret": "b"}
            ).status_code
            == 409
        )
        response = client.delete("/api/connections/google")
        assert response.status_code == 409
        answer = client.post("/api/connections/mailbox", json={"user": "me@x.com", "password": "p"})
        assert answer.status_code == 409 and not check.calls
        body = client.get("/api/connections").json()
    assert body["google"]["source"] == "env" and body["mailbox"]["source"] == "env"
    assert PASSWORD not in json.dumps(body)


def test_a_changed_key_makes_saved_secrets_unreadable_not_fatal(tmp_path):
    settings = Settings(db_path=tmp_path / "viewflare.db", secret_key=ENV_KEY)
    init_db(settings.db_path)
    conn = connect(settings.db_path)
    connections.save(conn, settings, {"google_client_id": "a", "google_client_secret": "b"})
    other = Settings(db_path=settings.db_path, secret_key=Fernet.generate_key().decode())
    assert not connections.effective(conn, other).google_configured


def test_forgetting_removes_the_saved_values(client):
    client.put("/api/connections/google", json={"client_id": "a", "client_secret": "b"})
    body = client.delete("/api/connections/google").json()
    assert body["google"]["state"] == "not_set_up"


def test_the_scheduler_picks_up_a_mailbox_set_up_later(tmp_path, check, monkeypatch):
    seen = []
    monkeypatch.setattr(emails, "run_once", lambda conn, settings: seen.append(settings))
    with make_client(tmp_path) as client:
        refresher = scheduler.AutoRefresh(
            tmp_path / "data" / "viewflare.db", "", client.app.state.settings
        )
        refresher.tick()
        assert seen == []
        client.post(
            "/api/connections/mailbox", json={"user": "me@hostinger.com", "password": PASSWORD}
        )
        refresher.tick()
    assert seen and seen[0].imap_configured and seen[0].imap_host == "imap.hostinger.com"


# --- Google client file -----------------------------------------------------------------


def test_client_file_gives_the_id_and_secret():
    assert connections.parse_client_file(client_file()) == (CLIENT_ID, CLIENT_SECRET)


def test_client_file_with_a_byte_order_mark_is_accepted():
    assert connections.parse_client_file(b"\xef\xbb\xbf" + client_file())[0] == CLIENT_ID


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (b"not json", "not JSON"),
        (b"[1, 2]", "not a Google client file"),
        (
            json.dumps({"installed": {"client_id": "a", "client_secret": "b"}}).encode(),
            "Web application",
        ),
        (json.dumps({"other": {}}).encode(), "not a Google client file"),
        (json.dumps({"web": {"client_id": "a"}}).encode(), "no client secret"),
        (json.dumps({"web": {"client_id": "a", "client_secret": 5}}).encode(), "no client secret"),
        (client_file(client_secret=" "), "Both"),
        (b"x" * (connections.MAX_CLIENT_FILE_BYTES + 1), "too big"),
    ],
)
def test_client_file_rejects_other_shapes(raw, message):
    with pytest.raises(connections.SetupError, match=message):
        connections.parse_client_file(raw)


def test_the_file_endpoint_saves_the_client(client):
    answer = client.post("/api/connections/google/file", content=client_file())
    assert answer.status_code == 200
    assert answer.json()["google"]["client_id"] == CLIENT_ID
    assert CLIENT_SECRET not in answer.text


def test_the_file_endpoint_says_what_is_wrong(client):
    answer = client.post("/api/connections/google/file", content=b'{"installed": {}}')
    assert answer.status_code == 422 and "Web application" in answer.json()["detail"]["message"]


def test_the_file_endpoint_limits_the_size(client):
    big = b" " * (connections.MAX_CLIENT_FILE_BYTES + 1)
    answer = client.post("/api/connections/google/file", content=big)
    assert answer.status_code == 413
    assert client.get("/api/connections").json()["google"]["state"] == "not_set_up"


def test_pasted_values_are_checked(client):
    answer = client.put("/api/connections/google", json={"client_id": "a b", "client_secret": "c"})
    assert answer.status_code == 422 and answer.json()["detail"]["field"] == "client_id"


# --- the mailbox ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("address", "host"),
    [
        ("me@hostinger.com", "imap.hostinger.com"),
        ("Me@Gmail.com", "imap.gmail.com"),
        ("me@outlook.com", "outlook.office365.com"),
        ("me@hotmail.com", "outlook.office365.com"),
        ("me@mychannel.fr", "imap.mychannel.fr"),
        ("me", ""),
        ("me@", ""),
        ("", ""),
    ],
)
def test_the_server_is_guessed_from_the_address(address, host):
    assert connections.guess_imap_host(address) == host


def test_test_connection_saves_on_success(client, check):
    answer = client.post(
        "/api/connections/mailbox", json={"user": "me@hostinger.com", "password": PASSWORD}
    )
    assert answer.status_code == 200
    assert check.calls == [("imap.hostinger.com", 993, "me@hostinger.com", PASSWORD)]
    mailbox = answer.json()["mailbox"]
    assert mailbox["state"] == "ready" and mailbox["source"] == "app"
    assert mailbox["host"] == "imap.hostinger.com" and mailbox["user"] == "me@hostinger.com"


def test_a_failed_test_saves_nothing_and_leaks_nothing(client, check):
    check.state["fail"] = "The mailbox refused the sign-in or the request."
    answer = client.post(
        "/api/connections/mailbox", json={"user": "me@hostinger.com", "password": PASSWORD}
    )
    assert answer.status_code == 400 and PASSWORD not in answer.text
    assert client.get("/api/connections").json()["mailbox"]["state"] == "not_set_up"


def test_a_blank_password_keeps_the_saved_one(client, check):
    client.post("/api/connections/mailbox", json={"user": "me@hostinger.com", "password": PASSWORD})
    client.post(
        "/api/connections/mailbox",
        json={"user": "me@hostinger.com", "password": ""},
    )
    assert check.calls[-1] == ("imap.hostinger.com", 993, "me@hostinger.com", PASSWORD)


def test_a_first_save_needs_a_password(client, check):
    answer = client.post("/api/connections/mailbox", json={"user": "me@hostinger.com"})
    assert answer.status_code == 422 and answer.json()["detail"]["field"] == "password"
    assert not check.calls


def test_the_server_must_be_known_when_it_cannot_be_guessed(client, check):
    answer = client.post("/api/connections/mailbox", json={"user": "nobody", "password": "p"})
    assert answer.status_code == 422 and not check.calls


class ReadOnlyImap:
    commands: list[tuple] = []

    def __init__(self, host, port, **kwargs):
        pass

    def login(self, user, password):
        self.commands.append(("login",))
        return "OK", []

    def select(self, mailbox="INBOX", readonly=False):
        self.commands.append(("select", mailbox, readonly))
        return "OK", [b"1"]

    def logout(self):
        self.commands.append(("logout",))

    def __getattr__(self, name):  # anything else (store, copy, expunge...) is a failure
        raise AttributeError(f"The test connection must not call {name}")


def test_the_real_test_only_signs_in_and_opens_inbox_read_only():
    ReadOnlyImap.commands = []
    emails.check_mailbox("h", 993, "me", PASSWORD, client_class=ReadOnlyImap)
    assert ReadOnlyImap.commands == [("login",), ("select", "INBOX", True), ("logout",)]


def test_the_test_error_never_holds_the_password():
    class Refusing(ReadOnlyImap):
        def login(self, user, password):
            raise __import__("imaplib").IMAP4.error(f"bad login {password}")

    with pytest.raises(emails.EmailError) as caught:
        emails.check_mailbox("h", 993, "me", PASSWORD, client_class=Refusing)
    assert PASSWORD not in str(caught.value)


def test_a_failed_mailbox_run_shows_as_an_error(client, check):
    client.post("/api/connections/mailbox", json={"user": "me@hostinger.com", "password": PASSWORD})
    conn = connect(client.app.state.settings.db_path)
    with conn:
        conn.execute(
            "INSERT INTO job_runs (job, started_at, finished_at, ok, message) "
            "VALUES ('emails', 'a', 'b', 0, 'The mailbox refused the sign-in or the request.')"
        )
    mailbox = client.get("/api/connections").json()["mailbox"]
    assert mailbox["state"] == "error" and "refused" in mailbox["error"]


# --- Origin check -----------------------------------------------------------------------


CHANGES = [
    ("put", "/api/connections/google", {"json": {"client_id": "a", "client_secret": "b"}}),
    ("post", "/api/connections/google/file", {"content": b"{}"}),
    ("delete", "/api/connections/google", {}),
    ("post", "/api/connections/mailbox", {"json": {"user": "me@x.com", "password": "p"}}),
    ("delete", "/api/connections/mailbox", {}),
]


@pytest.mark.parametrize(("method", "path", "kwargs"), CHANGES)
def test_changes_from_another_page_are_refused(client, check, method, path, kwargs):
    answer = getattr(client, method)(path, headers={"Origin": "http://evil.example"}, **kwargs)
    assert answer.status_code == 403 and not check.calls


@pytest.mark.parametrize(("method", "path", "kwargs"), CHANGES)
def test_changes_through_another_host_name_are_refused(client, check, method, path, kwargs):
    answer = getattr(client, method)(path, headers={"Host": "evil.example"}, **kwargs)
    assert answer.status_code == 403 and not check.calls


def test_nothing_is_saved_by_a_refused_change(client):
    client.put(
        "/api/connections/google",
        json={"client_id": "a", "client_secret": "b"},
        headers={"Origin": "http://evil.example"},
    )
    assert client.get("/api/connections").json()["google"]["state"] == "not_set_up"


# --- review fixes -----------------------------------------------------------------------


def test_a_saved_password_is_not_sent_to_another_server(client, check):
    client.post("/api/connections/mailbox", json={"user": "me@hostinger.com", "password": PASSWORD})
    check.calls.clear()
    answer = client.post(
        "/api/connections/mailbox",
        json={"user": "me@hostinger.com", "host": "imap.evil.example"},
    )
    assert answer.status_code == 422 and not check.calls


def test_reading_connections_checks_the_host(client):
    assert client.get("/api/connections", headers={"Host": "evil.example"}).status_code == 403


def test_cross_site_fetches_are_refused(client):
    answer = client.delete("/api/connections/google", headers={"Sec-Fetch-Site": "cross-site"})
    assert answer.status_code == 403


def test_secrets_cannot_be_entered_on_a_server_open_to_the_network(tmp_path):
    with make_client(tmp_path, host="0.0.0.0") as client:
        answer = client.put(
            "/api/connections/google", json={"client_id": "a", "client_secret": "b"}
        )
    assert answer.status_code == 403


def test_a_lost_key_shows_an_error_not_a_silent_reset(tmp_path):
    with make_client(tmp_path) as client:
        client.put("/api/connections/google", json={"client_id": "a", "client_secret": "b"})
    (tmp_path / "data" / KEY_FILE_NAME).unlink()
    with make_client(tmp_path) as client:
        google = client.get("/api/connections").json()["google"]
    assert google["state"] == "error" and "set it up again" in google["error"].lower()


def test_no_temporary_key_file_is_left_behind(tmp_path):
    load_or_create_key(tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == [KEY_FILE_NAME]


# --- the setup assistant: YouTube key ---------------------------------------------------

YT_KEY = "k" * 30


@pytest.fixture
def key_check(monkeypatch):
    """Replaces the one YouTube call: a reply, or an HTTP failure when `status` is set."""
    from viewflare import youtube

    state = {"status": None, "calls": []}

    def fake(url, api_key):
        state["calls"].append((url, api_key))
        if state["status"]:
            raise youtube.YouTubeError(f"YouTube API error {state['status']}: x", state["status"])
        return {"items": [{"id": youtube.TEST_CHANNEL_ID}]}

    monkeypatch.setattr(youtube, "get_json", fake)
    return state


def usage(tmp_path):
    conn = connect(tmp_path / "data" / "viewflare.db")
    row = conn.execute("SELECT SUM(units) FROM api_usage WHERE platform = 'youtube'").fetchone()
    return row[0] or 0


def test_a_working_key_is_tested_counted_and_saved_encrypted(client, key_check, tmp_path):
    answer = client.put("/api/connections/youtube", json={"api_key": YT_KEY})
    assert answer.status_code == 200 and YT_KEY not in answer.text
    assert answer.json()["youtube"] == {
        "state": "ready",
        "source": "app",
        "error": None,
        "key_set": True,
    }
    assert len(key_check["calls"]) == 1 and key_check["calls"][0][1] == YT_KEY
    assert YT_KEY not in key_check["calls"][0][0]  # sent in a header, not in the address
    assert usage(tmp_path) == 1
    stored = sqlite3.connect(tmp_path / "data" / "viewflare.db").execute(
        "SELECT value FROM app_settings WHERE key = 'youtube_api_key'"
    )
    assert YT_KEY not in stored.fetchone()[0]


@pytest.mark.parametrize(
    ("status", "message"), [(400, "does not accept"), (403, "not allowed"), (500, "500")]
)
def test_a_bad_key_says_why_and_is_not_saved(client, key_check, tmp_path, status, message):
    key_check["status"] = status
    answer = client.put("/api/connections/youtube", json={"api_key": YT_KEY})
    assert answer.status_code == 400 and message in answer.json()["detail"]["message"]
    assert YT_KEY not in answer.text
    assert client.get("/api/connections").json()["youtube"]["state"] == "not_set_up"
    assert usage(tmp_path) == 1  # a failed call still costs quota


def test_a_key_with_spaces_is_refused_without_a_call(client, key_check):
    answer = client.put("/api/connections/youtube", json={"api_key": "ab cd"})
    assert answer.status_code == 422 and not key_check["calls"]


def test_env_key_wins_and_cannot_be_replaced(tmp_path, key_check):
    with make_client(tmp_path, youtube_api_key="env-key") as client:
        answer = client.put("/api/connections/youtube", json={"api_key": YT_KEY})
        body = client.get("/api/connections").json()
    assert answer.status_code == 409 and not key_check["calls"]
    assert body["youtube"]["source"] == "env" and "env-key" not in json.dumps(body)


def test_the_saved_key_is_used_without_a_restart(tmp_path, key_check):
    with make_client(tmp_path) as client:
        client.put("/api/connections/youtube", json={"api_key": YT_KEY})
        conn = connect(tmp_path / "data" / "viewflare.db")
        assert connections.effective(conn, client.app.state.settings).youtube_api_key == YT_KEY


def test_the_scheduler_refreshes_with_a_key_saved_later(tmp_path, key_check, monkeypatch):
    seen = []
    monkeypatch.setattr(scheduler, "run_once", lambda conn, key, settings: seen.append(key))
    with make_client(tmp_path) as client:
        refresher = scheduler.AutoRefresh(
            tmp_path / "data" / "viewflare.db", "", client.app.state.settings
        )
        refresher.tick()
        assert seen == []
        client.put("/api/connections/youtube", json={"api_key": YT_KEY})
        refresher.tick()
    assert seen == [YT_KEY]


def test_the_video_pages_use_the_saved_key(tmp_path, key_check):
    with make_client(tmp_path) as client:
        before = client.post("/api/videos/refresh")
        client.put("/api/connections/youtube", json={"api_key": YT_KEY})
        after = client.post("/api/videos/refresh")
    assert before.status_code == 400 and after.status_code == 200


def test_the_key_can_be_forgotten(client, key_check):
    client.put("/api/connections/youtube", json={"api_key": YT_KEY})
    response = client.delete("/api/connections/youtube")
    assert response.json()["youtube"]["state"] == "not_set_up"


def test_the_assistant_starts_empty_and_follows_the_steps(client, key_check):
    setup = client.get("/api/connections").json()["setup"]
    assert setup["nothing_set_up"] and setup["done"] == 0 and setup["total"] == 4
    after = client.post("/api/connections/setup/apis").json()["setup"]
    assert [s["done"] for s in after["steps"]] == [True, False, False, False]
    assert not after["nothing_set_up"]
    client.put("/api/connections/youtube", json={"api_key": YT_KEY})
    client.post("/api/connections/google/file", content=client_file())
    final = client.get("/api/connections").json()["setup"]
    assert final["done"] == 3  # no channel to connect yet
    assert [s["id"] for s in final["steps"]] == ["apis", "youtube", "google", "channels"]


def test_a_key_or_client_proves_step_one(client, key_check):
    client.put("/api/connections/youtube", json={"api_key": YT_KEY})
    steps = client.get("/api/connections").json()["setup"]["steps"]
    assert [s["done"] for s in steps] == [True, True, False, False]


def test_steps_done_in_env_show_as_done(tmp_path):
    with make_client(
        tmp_path, youtube_api_key="k", google_client_id="a", google_client_secret="b"
    ) as client:
        setup = client.get("/api/connections").json()["setup"]
    assert setup["done"] == 3


@pytest.mark.parametrize(
    ("method", "path", "kwargs"),
    [
        ("put", "/api/connections/youtube", {"json": {"api_key": "abc"}}),
        ("delete", "/api/connections/youtube", {}),
        ("post", "/api/connections/setup/apis", {}),
    ],
)
def test_new_changes_check_the_origin_and_the_host(client, key_check, method, path, kwargs):
    for headers in ({"Origin": "http://evil.example"}, {"Host": "evil.example"}):
        assert getattr(client, method)(path, headers=headers, **kwargs).status_code == 403
    assert not key_check["calls"]


def test_a_lost_key_also_flags_the_youtube_key(tmp_path, key_check):
    with make_client(tmp_path) as client:
        client.put("/api/connections/youtube", json={"api_key": YT_KEY})
    (tmp_path / "data" / KEY_FILE_NAME).unlink()
    with make_client(tmp_path) as client:
        assert client.get("/api/connections").json()["youtube"]["state"] == "error"


def test_key_tests_are_spaced_out(tmp_path, key_check, monkeypatch):
    from viewflare import app as app_module

    monkeypatch.setattr(app_module, "KEY_TEST_COOLDOWN_SECONDS", 60)
    with make_client(tmp_path) as client:
        first = client.put("/api/connections/youtube", json={"api_key": YT_KEY})
        second = client.put("/api/connections/youtube", json={"api_key": YT_KEY})
    assert first.status_code == 200 and second.status_code == 429
    assert len(key_check["calls"]) == 1


def test_no_test_when_the_daily_quota_is_used_up(client, key_check):
    from viewflare import videos

    conn = connect(client.app.state.settings.db_path)
    videos.record_usage(conn, videos.DAILY_QUOTA)
    answer = client.put("/api/connections/youtube", json={"api_key": YT_KEY})
    assert answer.status_code == 429 and not key_check["calls"]


def test_a_key_with_odd_characters_is_refused_before_any_call(client, key_check):
    for odd in ("clé-é", "a\x00b"):
        assert client.put("/api/connections/youtube", json={"api_key": odd}).status_code == 422
    assert not key_check["calls"]


# --- the last step: connect each channel ------------------------------------------------


def add_channel(tmp_path, name, platform_id="UC1", *, archived=False, connected=None):
    """A channel with a YouTube account; `connected` None, False (broken) or True."""
    conn = connect(tmp_path / "data" / "viewflare.db")
    with conn:
        channel = conn.execute(
            "INSERT INTO channels (name, archived_at) VALUES (?, ?)",
            (name, "2026-01-01" if archived else None),
        ).lastrowid
        account = conn.execute(
            "INSERT INTO accounts (channel_id, platform, platform_id, handle) "
            "VALUES (?, 'youtube', ?, '@x')",
            (channel, platform_id),
        ).lastrowid
        if connected is not None:
            conn.execute(
                "INSERT INTO google_connections "
                "(account_id, refresh_token, scope, needs_reconnect) "
                "VALUES (?, 'x', 's', ?)",
                (account, int(not connected)),
            )
    return channel


def states(client):
    body = client.get("/api/connections").json()
    return body["channels"], body["setup"]["steps"][3]


def test_each_channel_is_listed_with_its_state(client):
    a = add_channel(client.app.state.settings.db_path.parent.parent, "A", "UC1", connected=True)
    b = add_channel(client.app.state.settings.db_path.parent.parent, "B", "UC2")
    c = add_channel(client.app.state.settings.db_path.parent.parent, "C", "UC3", connected=False)
    channels, _ = states(client)
    assert [(x["id"], x["connected"], x["needs_reconnect"]) for x in channels] == [
        (a, True, False),
        (b, False, False),
        (c, False, True),
    ]


def test_archived_and_unknown_channels_are_left_out(client):
    root = client.app.state.settings.db_path.parent.parent
    add_channel(root, "Old", "UC1", archived=True)
    add_channel(root, "Pending", None)
    assert states(client)[0] == []


def test_last_step_needs_google_and_every_channel(client):
    root = client.app.state.settings.db_path.parent.parent
    add_channel(root, "A", "UC1", connected=True)
    add_channel(root, "B", "UC2")
    client.post("/api/connections/google/file", content=client_file())
    assert states(client)[1] == {"id": "channels", "done": False}
    conn = connect(client.app.state.settings.db_path)
    with conn:
        conn.execute(
            "INSERT INTO google_connections (account_id, refresh_token, scope) "
            "SELECT id, 'x', 's' FROM accounts WHERE platform_id = 'UC2'"
        )
    assert states(client)[1] == {"id": "channels", "done": True}


def test_last_step_is_not_done_before_google_is_set_up(client):
    add_channel(client.app.state.settings.db_path.parent.parent, "A", "UC1", connected=True)
    assert states(client)[1]["done"] is False


def test_the_state_never_holds_a_token(client):
    add_channel(client.app.state.settings.db_path.parent.parent, "A", "UC1", connected=True)
    assert "refresh" not in client.get("/api/connections").text


# --- The built-in Google client (Desktop app, loopback redirect) --------------------------

BUILTIN_ID = "999-builtin.apps.googleusercontent.com"
BUILTIN_SECRET = "b" * 24  # built at runtime: no literal secret in the repository


def db_with_key(tmp_path):
    path = tmp_path / "data" / "viewflare.db"
    init_db(path)
    return connect(path)


@pytest.fixture
def builtin(monkeypatch):
    from viewflare import builtin_client

    monkeypatch.setattr(builtin_client, "CLIENT_ID", BUILTIN_ID)
    monkeypatch.setattr(builtin_client, "CLIENT_SECRET", BUILTIN_SECRET)


def test_builtin_client_is_empty_in_the_repository():
    from viewflare import builtin_client

    # A real value must only appear in a release commit, never by accident.
    assert builtin_client.credentials() is None or builtin_client.CLIENT_ID.endswith(
        ".apps.googleusercontent.com"
    )


def test_without_a_builtin_client_the_app_falls_back(tmp_path):
    conn = db_with_key(tmp_path)
    status = connections.status(conn, Settings(secret_key=ENV_KEY))
    assert status["google"]["state"] == "not_set_up"
    assert status["google"]["builtin_available"] is False
    assert [s["id"] for s in status["setup"]["steps"]] == ["apis", "youtube", "google", "channels"]


def test_builtin_client_is_used_when_nobody_brought_one(tmp_path, builtin):
    conn = db_with_key(tmp_path)
    base = Settings(secret_key=ENV_KEY, port=8123)
    now = connections.effective(conn, base)
    assert (now.google_client_id, now.google_client_secret) == (BUILTIN_ID, BUILTIN_SECRET)
    assert now.google_builtin and now.google_configured
    assert now.google_redirect_uri == "http://127.0.0.1:8123/api/google/callback"
    status = connections.status(conn, base)
    assert status["google"]["source"] == "builtin" and status["google"]["state"] == "ready"
    assert status["google"]["builtin_available"] is True
    assert status["google"]["client_id"] == ""  # the form for your own client stays empty
    assert [s["id"] for s in status["setup"]["steps"]] == ["youtube", "channels"]


def test_own_client_in_the_app_beats_the_builtin_one(tmp_path, builtin):
    conn = db_with_key(tmp_path)
    base = Settings(secret_key=ENV_KEY)
    connections.save(
        conn, base, {"google_client_id": CLIENT_ID, "google_client_secret": CLIENT_SECRET}
    )
    now = connections.effective(conn, base)
    assert now.google_client_id == CLIENT_ID and not now.google_builtin
    assert now.google_redirect_uri == base.google_redirect_uri
    assert connections.status(conn, base)["google"]["source"] == "app"


def test_own_client_in_env_beats_everything(tmp_path, builtin):
    conn = db_with_key(tmp_path)
    base = Settings(
        secret_key=ENV_KEY, google_client_id=CLIENT_ID, google_client_secret=CLIENT_SECRET
    )
    now = connections.effective(conn, base)
    assert now.google_client_id == CLIENT_ID and not now.google_builtin
    assert connections.status(conn, base)["google"]["source"] == "env"


def test_builtin_client_is_never_used_on_a_server(tmp_path, builtin):
    conn = db_with_key(tmp_path)
    base = Settings(secret_key=ENV_KEY, host="0.0.0.0")
    assert not connections.effective(conn, base).google_configured
    assert connections.status(conn, base)["google"]["builtin_available"] is False


def test_loopback_redirect_follows_the_real_port_and_host():
    from viewflare.builtin_client import loopback_redirect

    assert loopback_redirect("127.0.0.1", 8000) == "http://127.0.0.1:8000/api/google/callback"
    assert loopback_redirect("localhost", 51234) == "http://127.0.0.1:51234/api/google/callback"
    assert loopback_redirect("::1", 9) == "http://[::1]:9/api/google/callback"


def test_sign_in_url_uses_pkce_loopback_and_read_only_scopes(tmp_path, builtin):
    from urllib.parse import parse_qs, urlparse

    from viewflare import studio

    conn = db_with_key(tmp_path)
    url = studio.begin_connect_new(conn, connections.effective(conn, Settings(secret_key=ENV_KEY)))
    query = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    assert query["client_id"] == BUILTIN_ID
    assert query["redirect_uri"].startswith("http://127.0.0.1:8000/")
    assert query["code_challenge_method"] == "S256" and query["code_challenge"]
    assert set(query["scope"].split()) == {
        "https://www.googleapis.com/auth/yt-analytics.readonly",
        "https://www.googleapis.com/auth/youtube.readonly",
    }
    assert "client_secret" not in url
