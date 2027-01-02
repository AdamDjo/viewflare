"""Accounts mode: signing in with Google, sessions, invitations and what is closed without."""

import dataclasses
import re
import threading
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import database
import pytest
from fake_google import FakeGoogle, person
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

from viewflare.accounts import attempts, invitations, sign_in, users
from viewflare.accounts.sessions import LIFETIME_SECONDS, Sessions
from viewflare.accounts.tokens import digest
from viewflare.api.access import OPEN_PATHS
from viewflare.app import create_app
from viewflare.core.config import Settings, load_settings
from viewflare.core.db import init_db, open_db

OWNER = person("sub-owner", "owner@example.com")
GUEST = person("sub-guest", "guest@example.com")
ONLINE = "https://viewflare.example.com"


@pytest.fixture
def settings(tmp_path):
    init_db(database.URL)
    return Settings(
        database_url=database.URL,
        data_dir=tmp_path,
        accounts=True,
        owner_email="owner@example.com",
        sign_in_client_id="client-id",
        sign_in_client_secret="client-secret",
    )


@pytest.fixture
def online(settings):
    return dataclasses.replace(
        settings,
        host="0.0.0.0",
        public_url=ONLINE,
        behind_proxy=True,
    )


@pytest.fixture
def google(monkeypatch):
    return FakeGoogle(monkeypatch)


def browser(settings, base_url="http://localhost") -> TestClient:
    return TestClient(create_app(settings), base_url=base_url, follow_redirects=False)


def begin(client, invitation=None) -> str:
    """Start a sign-in; returns the state Google sends back."""
    answer = client.post("/api/auth/google/start", json={"invitation": invitation})
    assert answer.status_code == 200, answer.text
    return parse_qs(urlparse(answer.json()["url"]).query)["state"][0]


def come_back(client, google, claims, state):
    params = {"state": state, "code": google.code_for(claims)}
    return client.get("/api/auth/google/callback", params=params)


def enter(client, google, claims, invitation=None) -> str:
    """Sign in all the way; returns where the browser is sent."""
    answer = come_back(client, google, claims, begin(client, invitation))
    assert answer.status_code == 303
    return answer.headers["location"]


def invite(client) -> str:
    answer = client.post("/api/invitations")
    assert answer.status_code == 200, answer.text
    link = answer.json()["link"]
    assert "/#/invite/" in link
    return link.rsplit("/", 1)[1]


def owner_and_invitation(settings, google):
    owner = browser(settings)
    assert enter(owner, google, OWNER) == "/#/"
    return owner, invite(owner)


def rows(query, *params):
    with open_db(database.APP_URL, database.OWNER) as conn:
        return [dict(row) for row in conn.execute(query, params or None)]


# --- Modes -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "said"),
    [
        ({"host": "0.0.0.0", "accounts": False}, "VIEWFLARE_ACCOUNTS"),
        ({"accounts": False, "public_url": ONLINE}, "VIEWFLARE_ACCOUNTS"),
        ({"host": "0.0.0.0"}, "VIEWFLARE_PUBLIC_URL"),
        ({"host": "0.0.0.0", "public_url": "http://localhost:8000"}, "VIEWFLARE_PUBLIC_URL"),
        ({"public_url": "http://viewflare.example.com"}, "https"),
        ({"public_url": f"{ONLINE}/app"}, "no path"),
        ({"public_url": ONLINE}, "VIEWFLARE_BEHIND_PROXY"),
        ({"accounts": False, "behind_proxy": True}, "VIEWFLARE_ACCOUNTS"),
        ({"owner_email": ""}, "VIEWFLARE_OWNER_EMAIL"),
        ({"sign_in_client_secret": ""}, "GOOGLE_CLIENT_SECRET"),
    ],
)
def test_the_app_refuses_to_start_open_or_half_set_up(settings, changes, said):
    with pytest.raises(SystemExit, match=said):
        create_app(dataclasses.replace(settings, **changes))


def test_settings_from_the_environment():
    env = {
        "VIEWFLARE_ACCOUNTS": "on",
        "VIEWFLARE_PUBLIC_URL": "HTTPS://ViewFlare.Example.com/",
        "VIEWFLARE_OWNER_EMAIL": "Owner@Example.com",
        "GOOGLE_CLIENT_ID": "shared",
        "GOOGLE_CLIENT_SECRET": "shared-secret",
    }
    loaded = load_settings(env)
    assert loaded.accounts and not loaded.is_local_only and not loaded.behind_proxy
    assert loaded.owner_email == "owner@example.com"
    assert loaded.sign_in_client_id == "shared"
    assert loaded.sign_in_redirect_uri == f"{ONLINE}/api/auth/google/callback"
    assert loaded.google_redirect_uri == f"{ONLINE}/api/google/callback"
    own = load_settings(
        env | {"VIEWFLARE_SIGN_IN_CLIENT_ID": "own", "VIEWFLARE_SIGN_IN_CLIENT_SECRET": "own-s"}
    )
    assert (own.sign_in_client_id, own.sign_in_client_secret) == ("own", "own-s")
    assert load_settings({}).accounts is False


def test_local_mode_has_no_sign_in_and_one_owner(settings):
    local = dataclasses.replace(settings, accounts=False)
    with TestClient(create_app(local), base_url="http://localhost") as client:
        assert client.get("/api/channels").status_code == 200
        assert client.get("/api/auth/session").json()["accounts"] is False
        assert client.get("/api/invitations").status_code == 404
        assert client.post("/api/auth/google/start", json={}).status_code == 404
    assert rows("SELECT email FROM users WHERE is_superuser") == [
        {"email": users.LOCAL_OWNER_EMAIL}
    ]


# --- Closed without a session --------------------------------------------------------------


def every_api_call(app):
    """Each method and path of the app's routes, with a value in place of each parameter."""
    for route in iter_route_contexts(app.routes):
        path = getattr(route, "path", None)
        if path is None or not path.startswith("/api"):
            continue
        assert route.methods, f"{path}: a route the guard's test does not know how to call"
        for method in route.methods:
            yield method, re.sub(r"\{[^}]+\}", "1", path)


def test_every_route_refuses_a_request_without_a_session(settings):
    app = create_app(settings)
    client = TestClient(app, base_url="http://localhost", follow_redirects=False)
    calls = set(every_api_call(app))
    assert {("GET", "/api/channels"), ("GET", "/api/openapi.json"), ("GET", "/api/docs")} <= calls
    assert len(calls) > 50
    for method, path in sorted(calls):
        if path in OPEN_PATHS:
            continue
        for cookie in (None, "viewflare_session=made-up"):
            answer = client.request(method, path, headers={"cookie": cookie} if cookie else {})
            assert answer.status_code == 401, (method, path)


def test_only_health_and_the_sign_in_routes_are_open():
    assert {
        "/api/health",
        "/api/auth/session",
        "/api/auth/google/start",
        "/api/auth/google/callback",
    } == OPEN_PATHS


def test_no_route_outside_the_api(settings, tmp_path):
    """The guard covers /api: the only other thing served is the built interface."""
    app = create_app(settings, web_dir=tmp_path / "none")
    paths = [getattr(route, "path", None) for route in iter_route_contexts(app.routes)]
    assert [path for path in paths if not str(path).startswith("/api")] == []


# --- Signing in ----------------------------------------------------------------------------


def test_the_owner_signs_in_and_takes_over_the_local_owner(settings, google):
    with open_db(database.APP_URL, database.OWNER) as conn:
        local = users.owner(conn)
    client = browser(settings)
    answer = client.post("/api/auth/google/start", json={})
    url = urlparse(answer.json()["url"])
    query = parse_qs(url.query)
    assert url.netloc == "accounts.google.com"
    assert query["scope"] == ["openid email profile"]
    assert query["redirect_uri"] == ["http://localhost:8000/api/auth/google/callback"]
    assert query["code_challenge_method"] == ["S256"]

    answer = come_back(client, google, OWNER, query["state"][0])
    assert answer.headers["location"] == "/#/"
    assert google.exchanged[0]["code_verifier"]
    cookie = next(c for c in answer.headers.get_list("set-cookie") if "_session=" in c)
    assert cookie.startswith("viewflare_session=")
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Secure" not in cookie

    assert client.get("/api/channels").status_code == 200
    who = client.get("/api/auth/session").json()["user"]
    assert who == {"email": "owner@example.com", "name": "Sam", "is_owner": True}
    assert rows("SELECT id, email FROM users") == [{"id": local.id, "email": OWNER["email"]}]
    stored = rows("SELECT token FROM sessions")[0]["token"]
    assert stored == digest(client.cookies["viewflare_session"])
    assert rows("SELECT access_token, refresh_token FROM oauth_accounts") == [
        {"access_token": "", "refresh_token": None}
    ]


def test_online_the_cookie_is_host_bound_and_secure(online, google):
    client = browser(online, ONLINE)
    answer = come_back(client, google, OWNER, begin(client))
    cookie = next(c for c in answer.headers.get_list("set-cookie") if "_session=" in c)
    assert cookie.startswith("__Host-viewflare_session=")
    assert "HttpOnly" in cookie and "Secure" in cookie and "Path=/" in cookie
    assert "Domain" not in cookie
    assert client.get("/api/channels").status_code == 200
    # Server secrets still come from the environment only.
    body = {"client_id": "a", "client_secret": "b"}
    assert client.put("/api/connections/google", json=body).status_code == 403


@pytest.mark.parametrize("verified", [False, None, "true", 1])
def test_no_verified_email_no_account(settings, google, verified):
    client = browser(settings)
    claims = OWNER | {"email_verified": verified}
    assert enter(client, google, claims) == "/#/sign-in?error=unverified"
    assert rows("SELECT 1 FROM oauth_accounts") == []
    assert client.get("/api/channels").status_code == 401


def test_a_new_person_needs_an_invitation(settings, google):
    owner, token = owner_and_invitation(settings, google)
    guest = browser(settings)
    assert enter(guest, google, GUEST) == "/#/sign-in?error=invitation_needed"
    assert enter(guest, google, GUEST, "made-up") == "/#/sign-in?error=invitation_invalid"
    assert enter(guest, google, GUEST, token) == "/#/"
    assert guest.get("/api/auth/session").json()["user"]["is_owner"] is False
    # The same Google account comes back without any invitation.
    assert enter(browser(settings), google, GUEST) == "/#/"
    assert owner.get("/api/invitations").json()["invitations"] == []
    used = rows("SELECT used_by, token_hash FROM invitations")[0]
    assert used["used_by"] and used["token_hash"] == digest(token)


def test_an_invitation_is_used_once(settings, google):
    _, token = owner_and_invitation(settings, google)
    assert enter(browser(settings), google, GUEST, token) == "/#/"
    other = person("sub-other", "other@example.com")
    assert enter(browser(settings), google, other, token) == "/#/sign-in?error=invitation_invalid"


@pytest.mark.parametrize(
    "ended", ["expires_at = now() - interval '1 second'", "revoked_at = now()"]
)
def test_an_expired_or_revoked_invitation_is_refused(settings, google, ended):
    _, token = owner_and_invitation(settings, google)
    with open_db(database.APP_URL, database.OWNER) as conn:
        conn.execute(f"UPDATE invitations SET {ended}")
    assert enter(browser(settings), google, GUEST, token) == "/#/sign-in?error=invitation_invalid"
    assert len(rows("SELECT 1 FROM users")) == 1


def test_the_owner_revokes_an_invitation(settings, google):
    owner, token = owner_and_invitation(settings, google)
    open_one = owner.get("/api/invitations").json()["invitations"][0]
    assert set(open_one) == {"id", "created_at", "expires_at"}
    path = f"/api/invitations/{open_one['id']}"
    first, again = owner.delete(path), owner.delete(path)
    assert (first.status_code, again.status_code) == (200, 404)
    assert enter(browser(settings), google, GUEST, token) == "/#/sign-in?error=invitation_invalid"


def test_two_accounts_are_never_linked_by_email(settings, google):
    _, token = owner_and_invitation(settings, google)
    # The owner's address, verified, but another Google account: not the owner.
    impostor = person("sub-impostor", "OWNER@example.com")
    assert enter(browser(settings), google, impostor) == "/#/sign-in?error=invitation_needed"
    assert enter(browser(settings), google, impostor, token) == "/#/sign-in?error=refused"
    assert rows("SELECT account_id FROM oauth_accounts") == [{"account_id": "sub-owner"}]
    # The refusal did not use up the invitation.
    assert enter(browser(settings), google, GUEST, token) == "/#/"
    second = invite(browser_of_owner(settings, google))
    twin = person("sub-twin", GUEST["email"])
    assert enter(browser(settings), google, twin, second) == "/#/sign-in?error=refused"


def browser_of_owner(settings, google):
    client = browser(settings)
    assert enter(client, google, OWNER) == "/#/"
    return client


def test_two_uses_of_one_invitation_at_once_make_one_account(settings, google):
    _, token = owner_and_invitation(settings, google)
    start = threading.Barrier(2)
    results = []

    def use(number):
        start.wait()
        try:
            sign_in.sign_in(
                Sessions(settings),
                settings,
                subject=f"sub-{number}",
                email=f"guest{number}@example.com",
                email_verified=True,
                name=None,
                invitation_hash=digest(token),
                previous_token=None,
            )
            results.append("in")
        except sign_in.Refused as exc:
            results.append(exc.code)

    threads = [threading.Thread(target=use, args=(number,)) for number in (1, 2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(results) == ["in", "invitation_invalid"]
    assert len(rows("SELECT 1 FROM users")) == 2


def test_only_the_owner_handles_invitations(settings, google):
    owner, token = owner_and_invitation(settings, google)
    guest = browser(settings)
    assert enter(guest, google, GUEST, token) == "/#/"
    assert guest.get("/api/invitations").status_code == 403
    refused = guest.post("/api/invitations")
    assert refused.status_code == 403
    revoked = guest.delete("/api/invitations/1")
    assert revoked.status_code == 403


def test_the_owner_removes_a_guest_and_can_invite_them_again(settings, google):
    owner, token = owner_and_invitation(settings, google)
    guest = browser(settings)
    joined = enter(guest, google, GUEST, token)
    assert joined == "/#/"
    (person,) = owner.get("/api/people").json()["people"]
    assert person["email"] == "guest@example.com"
    refused = guest.delete(f"/api/people/{person['id']}")
    assert refused.status_code == 403
    assert guest.get("/api/people").status_code == 403

    removed = owner.delete(f"/api/people/{person['id']}")
    assert removed.status_code == 200

    (closed,) = owner.get("/api/people").json()["people"]
    assert closed["erased_at"] is not None
    twice = owner.delete(f"/api/people/{person['id']}")
    assert twice.status_code == 404
    assert rows("SELECT 1 FROM sessions WHERE user_id = %s", person["id"]) == []
    assert guest.get("/api/channels").status_code == 401
    shut_out = enter(browser(settings), google, GUEST)
    assert shut_out == "/#/sign-in?error=refused"
    again = browser(settings)
    link = invite(owner)
    back = enter(again, google, GUEST, link)
    assert back == "/#/"
    assert again.get("/api/channels").status_code == 200
    assert len(rows("SELECT 1 FROM users")) == 2


def test_the_owner_cannot_be_removed(settings, google):
    owner = browser_of_owner(settings, google)
    (row,) = rows("SELECT id FROM users")

    refused = owner.delete(f"/api/people/{row['id']}")

    assert refused.status_code == 404
    assert owner.get("/api/channels").status_code == 200


# --- State ---------------------------------------------------------------------------------


def test_a_state_works_once(settings, google):
    client = browser(settings)
    state = begin(client)
    state_cookie = client.cookies["viewflare_sign_in"]
    assert come_back(client, google, OWNER, state).headers["location"] == "/#/"
    client.cookies.set("viewflare_sign_in", state_cookie)
    replayed = come_back(client, google, OWNER, state)
    assert replayed.headers["location"] == "/#/sign-in?error=failed"
    assert not any("_session=" in c for c in replayed.headers.get_list("set-cookie"))


def test_a_state_of_another_browser_is_refused(settings, google):
    attacker, victim = browser(settings), browser(settings)
    state = begin(attacker)
    for _ in range(2):  # without a sign-in of its own, then with one in progress
        answer = come_back(victim, google, OWNER, state)
        assert answer.headers["location"] == "/#/sign-in?error=failed"
        begin(victim)
    assert rows("SELECT 1 FROM sessions") == []


def test_an_old_state_is_refused(settings, google):
    client = browser(settings)
    state = begin(client)
    with open_db(database.APP_URL, database.OWNER) as conn:
        conn.execute("UPDATE sign_in_states SET created_at = now() - interval '11 minutes'")
    assert come_back(client, google, OWNER, state).headers["location"].endswith("failed")


@pytest.mark.parametrize(
    "params",
    [
        {"error": "access_denied"},
        {"code": "unknown"},
        {"code": "unknown", "next": "https://evil.example"},
    ],
)
def test_the_callback_only_leads_to_fixed_places(settings, google, params):
    client = browser(settings)
    answer = client.get("/api/auth/google/callback", params={"state": begin(client), **params})
    assert answer.headers["location"] in (
        "/#/sign-in?error=refused",
        "/#/sign-in?error=failed",
    )


# --- Sessions ------------------------------------------------------------------------------


def test_signing_out_ends_the_session(settings, google):
    client = browser_of_owner(settings, google)
    token = client.cookies["viewflare_session"]
    assert client.post("/api/auth/sign-out").status_code == 204
    client.cookies.set("viewflare_session", token)
    assert client.get("/api/channels").status_code == 401
    assert rows("SELECT 1 FROM sessions") == []


def test_each_sign_in_gets_a_new_session(settings, google):
    client = browser_of_owner(settings, google)
    first = client.cookies["viewflare_session"]
    assert enter(client, google, OWNER) == "/#/"
    assert client.cookies["viewflare_session"] != first
    assert len(rows("SELECT 1 FROM sessions")) == 1


def test_every_session_of_a_user_can_be_ended(settings, google):
    one, two = browser_of_owner(settings, google), browser_of_owner(settings, google)
    Sessions(settings).end_all(rows("SELECT id FROM users")[0]["id"])
    assert one.get("/api/channels").status_code == 401
    assert two.get("/api/channels").status_code == 401


def test_an_expired_session_is_refused(settings, google):
    client = browser_of_owner(settings, google)
    old = datetime.now(UTC) - timedelta(seconds=LIFETIME_SECONDS + 60)
    with open_db(database.APP_URL, database.OWNER) as conn:
        conn.execute("UPDATE sessions SET created_at = %s", (old,))
    assert client.get("/api/channels").status_code == 401
    assert client.get("/api/auth/session").json()["user"] is None


# --- Requests from other pages -------------------------------------------------------------


@pytest.mark.parametrize(
    "headers",
    [
        {"origin": "https://evil.example"},
        {"origin": "null"},
        {"sec-fetch-site": "cross-site"},
        {"origin": "http://other.localhost"},
    ],
)
def test_a_change_from_another_page_is_refused_even_signed_in(settings, google, headers):
    client = browser_of_owner(settings, google)
    for method, path in (
        ("POST", "/api/videos/refresh"),
        ("POST", "/api/invitations"),
        ("POST", "/api/auth/sign-out"),
        ("POST", "/api/auth/google/start"),
    ):
        assert client.request(method, path, headers=headers).status_code == 403, path
    assert client.get("/api/channels").status_code == 200


# --- Limits --------------------------------------------------------------------------------


def test_attempts_are_limited_across_restarts(settings):
    client = browser(settings)
    for _ in range(attempts.LIMIT):
        begin(client)
    for app in (client, browser(settings)):  # the same app, then a new one
        answer = app.post("/api/auth/google/start", json={})
        assert answer.status_code == 429
    answer = client.get("/api/auth/google/callback?state=a&code=b")
    assert answer.headers["location"] == "/#/sign-in?error=too_many"


@pytest.mark.parametrize(("behind_proxy", "status"), [(False, 429), (True, 200)])
def test_a_forwarded_address_counts_only_behind_a_proxy(settings, behind_proxy, status):
    client = browser(dataclasses.replace(settings, behind_proxy=behind_proxy))

    def start(number):
        # What the proxy saw is the last one; the first is whatever the visitor wrote.
        forwarded = {"x-forwarded-for": f"203.0.113.1, 198.51.100.{number}"}
        return client.post("/api/auth/google/start", json={}, headers=forwarded).status_code

    for number in range(attempts.LIMIT):
        assert start(number) == 200
    assert start(200) == status


def test_a_callback_without_a_started_sign_in_is_not_an_attempt(settings):
    client = browser(settings)
    for _ in range(attempts.LIMIT + 1):
        answer = client.get("/api/auth/google/callback?state=a&code=b")
        assert answer.headers["location"] == "/#/sign-in?error=failed"
        assert "set-cookie" not in answer.headers
    begin(client)


def test_only_the_last_forwarded_line_counts(settings):
    client = browser(dataclasses.replace(settings, behind_proxy=True))

    def start(number):
        lines = [("x-forwarded-for", f"198.51.100.{number}"), ("x-forwarded-for", "192.0.2.9")]
        return client.post("/api/auth/google/start", json={}, headers=lines).status_code

    for number in range(attempts.LIMIT):
        assert start(number) == 200
    assert start(200) == 429


def test_an_ipv6_client_is_its_whole_block():
    assert attempts.client_key("2001:db8::1") == attempts.client_key("2001:db8::ffff")
    assert attempts.client_key("::ffff:192.0.2.1") == "192.0.2.1"
    assert attempts.client_key("testclient") == "unknown"


def test_an_invitation_lasts_a_week(settings):
    with open_db(database.APP_URL, database.OWNER) as conn:
        made = invitations.create(conn, users.owner(conn).id)
    left = datetime.fromisoformat(made["expires_at"]) - datetime.now(UTC)
    assert timedelta(days=6) < left <= invitations.LIFETIME


# --- Channel sign-ins ----------------------------------------------------------------------


@pytest.mark.parametrize("network", ["google", "tiktok"])
def test_a_channel_sign_in_belongs_to_the_user_who_started_it(settings, google, network):
    with_keys = dataclasses.replace(
        settings,
        google_client_id="id",
        google_client_secret="secret",
        google_redirect_uri="http://localhost:8000/api/google/callback",
        tiktok_client_key="key",
        tiktok_client_secret="secret",
    )
    owner, token = owner_and_invitation(with_keys, google)
    guest = browser(with_keys)
    assert enter(guest, google, GUEST, token) == "/#/"
    url = owner.post(f"/api/{network}/connect").json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    callback = f"/api/{network}/callback"
    params = {"state": state, "error": "access_denied"}
    states = f"SELECT state FROM {network}_oauth_states"

    assert browser(with_keys).get(callback, params=params).status_code == 401
    assert guest.get(callback, params=params).status_code == 303
    assert rows(states) == [{"state": state}]  # untouched by someone else
    assert owner.get(callback, params=params).status_code == 303
    assert rows(states) == []
