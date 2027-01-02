"""One user never reads, changes or learns about another's data.

Two users hold a row in every personal table, and follow the same public channels. Every route of
the app is then called by one of them with the other's identifiers. The walk runs twice: with
both barriers, and with row level security switched off, so that the code barrier is proven alone.

A new route has no case here and fails the test until it gets one. A new table has no row here
and fails it too.
"""

import contextlib
import socket
from datetime import UTC, datetime

import database
import psycopg
import pytest
from fake_google import FakeGoogle
from fastapi.routing import iter_route_contexts
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from test_accounts import GUEST, OWNER, browser, enter, invite

from viewflare.core import db, roles
from viewflare.core.config import Settings
from viewflare.core.vault import Vault
from viewflare.jobs.worker import Worker
from viewflare.platforms import google, tiktok_api, youtube

UNKNOWN = 999_999
# Tables that row level security does not cover: see AGENTS.md for why.
OPEN_TABLES = {
    "api_usage",
    "invitations",
    "oauth_accounts",
    "reporting_usage",
    "schema_migrations",
    "sessions",
    "sign_in_attempts",
    "sign_in_states",
    "users",
}
# Belongs to the server, not to a user: everyone signed in reads it, only the owner writes it.
SHARED_TABLES = {"server_settings"}
# The worker's own state, which names nobody: anyone reads it, only the server writes it.
WORKER_TABLES = {"worker_state"}
# Held by the server for nobody in particular: a user can add a row and never read one.
# See tests/test_account.py.
SERVER_TABLES = {"erasure_log", "pending_revocations"}
# Each user's marker, and the numbers only their figures hold.
MARKS = {"owner": ("alpha", "1111111"), "guest": ("bravo", "2222222")}

# The same public accounts for both users: following a channel is not owning it.
SHARED_YOUTUBE = "UCsharedchannel0000000000"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Nothing here may reach a platform: the database does not go through Python's sockets."""
    real = socket.socket.connect

    def refuse(self, address):
        if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1"):
            raise OSError("no network in this test")
        return real(self, address)

    monkeypatch.setattr(socket.socket, "connect", refuse)


@pytest.fixture
def settings(tmp_path):
    return Settings(
        database_url=database.URL,
        data_dir=tmp_path,
        accounts=True,
        owner_email="owner@example.com",
        sign_in_client_id="client-id",
        sign_in_client_secret="client-secret",
        # Set up, so that the sign-in routes reach their identifier checks.
        google_client_id="google-client",
        google_client_secret="google-secret",
        tiktok_client_key="tiktok-key",
        tiktok_client_secret="tiktok-secret",
        tiktok_redirect_uri="http://localhost:8000/api/tiktok/callback",
    )


def admin() -> psycopg.Connection:
    """The schema owner, which no policy stops: it sees what really happened."""
    return psycopg.connect(database.URL, autocommit=True)


def personal_tables() -> list[str]:
    with admin() as conn:
        rows = conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        return sorted(
            {row[0] for row in rows} - OPEN_TABLES - SHARED_TABLES - SERVER_TABLES - WORKER_TABLES
        )


def seed(user_id: int, who: str) -> dict:
    """A row in every personal table, and the identifiers another user might try."""
    mark, number = MARKS[who][0], int(MARKS[who][1])
    now = datetime.now(UTC).replace(microsecond=0)
    today = now.date().isoformat()
    conn = database.connect(user_id)

    def add(table: str, **values) -> int | None:
        query = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
            sql.Identifier(table),
            sql.SQL(", ").join(map(sql.Identifier, values)),
            sql.SQL(", ").join(sql.Placeholder() * len(values)),
        )
        if table in ("channels", "accounts", "videos"):
            returning = query + sql.SQL(" RETURNING id")
            return conn.execute(returning, list(values.values())).fetchone()[0]
        conn.execute(query, list(values.values()))
        return None

    with db.transaction(conn):
        channel = add("channels", name=f"{mark} channel", email_alias=f"{mark}@example.com")
        youtube = add(
            "accounts",
            channel_id=channel,
            platform="youtube",
            platform_id=SHARED_YOUTUBE,
            handle="@shared",
            url=f"https://www.youtube.com/channel/{SHARED_YOUTUBE}",
            subscribers=number,
        )
        tiktok = add("accounts", channel_id=channel, platform="tiktok", handle="@shared")
        instagram = add("accounts", channel_id=channel, platform="instagram", handle="@shared")
        video = add(
            "videos",
            account_id=youtube,
            platform_id="shared-video",
            title=f"{mark} video",
            published_at=now,
            synced_at=now,
            format="video",
            views=number,
        )
        add("channel_features", channel_id=channel, feature="comments", enabled=True)
        add("channel_rpm", channel_id=channel, format="video", low=1, high=2, currency="USD")
        add("video_snapshots", video_id=video, taken_at=int(now.timestamp()), views=number)
        add(
            "video_changes",
            id=user_id * 1000,
            video_id=video,
            field="title",
            old_value=f"{mark} before",
            new_value=f"{mark} after",
            detected_at=now,
        )
        add(
            "comments_to_answer",
            account_id=youtube,
            comment_id="shared-comment",
            video_platform_id="shared-video",
            author=f"{mark} author",
            text=f"{mark} comment?",
            published_at=now,
        )
        add("scheduled_videos", account_id=youtube, platform_id="s", title=mark, publish_at=now)
        add("schedule_syncs", account_id=youtube, error=f"{mark} error")
        add("job_runs", job="videos", started_at=now, finished_at=now, message=f"{mark} job")
        add("update_turns", problem=f"{mark} problem", next_run_at=now, changed_at=now)
        add("user_api_usage", platform="youtube", day="2026-12-01", units=number)
        add("app_settings", key="discord_webhook_url", value=f"{mark} webhook", updated_at=now)
        add("google_connections", account_id=youtube, refresh_token=mark, scope=mark)
        add(
            "google_oauth_states",
            state=f"{mark}-google-state",
            account_id=youtube,
            intent="account",
            code_verifier="v",
            created_at=int(now.timestamp()),
        )
        add("instagram_connections", account_id=instagram, access_token=mark, connected_at=now)
        add(
            "tiktok_connections",
            account_id=tiktok,
            open_id="shared-open-id",
            access_token=mark,
            refresh_token=mark,
            access_expires_at=0,
            refresh_expires_at=0,
            scope=mark,
            connected_at=now,
        )
        add(
            "tiktok_oauth_states",
            state=f"{mark}-tiktok-state",
            channel_id=channel,
            code_verifier="v",
            created_at=int(now.timestamp()),
        )
        add("video_reach_days", account_id=youtube, video_platform_id="shared-video", day=today,
            impressions=number, clicks=1)  # fmt: skip
        add("video_studio_stats", video_id=video, impressions=number, updated_at=now)
        add("revenue_access", account_id=youtube)
        add("revenue_days", account_id=youtube, day=today, format="video", revenue=number,
            currency="USD")  # fmt: skip
        add("money_syncs", account_id=youtube, tried_at=now, revenue_error=f"{mark} error")
        for name in (
            "traffic_syncs",
            "retention_syncs",
            "search_term_syncs",
            "channel_analytics_syncs",
            "launch_history_syncs",
        ):
            add(name, account_id=youtube, error=f"{mark} error")
        for name in ("traffic_fetches", "search_term_fetches"):
            add(name, account_id=youtube, video_platform_id="shared-video", fetched_at=now)
        add("traffic_views", account_id=youtube, video_platform_id="shared-video",
            source=f"{mark} source", views=number)  # fmt: skip
        add("retention_curves", account_id=youtube, video_platform_id="shared-video",
            fetched_at=now, points="[[0.5, 0.5, 1.0]]")  # fmt: skip
        add("search_terms", account_id=youtube, video_platform_id="shared-video",
            term=f"{mark} term", views=number)  # fmt: skip
        add("channel_analytics_days", account_id=youtube, day=today, format="video", views=number)
        add("reach_source_jobs", account_id=youtube, job_id=mark, error=f"{mark} error")
        add("video_reach_source_days", account_id=youtube, day=today,
            video_platform_id="shared-video", source=f"{mark} source", impressions=number,
            clicks=1)  # fmt: skip
        add("launch_history_days", video_id=video, account_id=youtube, published=number)
    conn.close()
    return {
        "channel": channel,
        "account": youtube,
        "tiktok": tiktok,
        "instagram": instagram,
        "video": video,
        "google_state": f"{mark}-google-state",
        "tiktok_state": f"{mark}-tiktok-state",
    }


@pytest.fixture
def two_users(settings, monkeypatch):
    """The owner and a guest, both signed in, each with data in every personal table."""
    google = FakeGoogle(monkeypatch)
    owner = browser(settings)
    signed_in = enter(owner, google, OWNER)
    assert signed_in == "/#/"
    guest = browser(settings)
    link = invite(owner)
    joined = enter(guest, google, GUEST, link)
    assert joined == "/#/"
    with admin() as conn:
        ids = dict(conn.execute("SELECT email, id FROM users").fetchall())
        # Identifiers that cannot be mistaken for a count in an answer.
        for start, table in enumerate(("channels", "accounts", "videos"), start=81):
            conn.execute(f"ALTER SEQUENCE {table}_id_seq RESTART WITH {start}0000")
    return {
        "owner": (owner, seed(ids["owner@example.com"], "owner"), ids["owner@example.com"]),
        "guest": (guest, seed(ids["guest@example.com"], "guest"), ids["guest@example.com"]),
    }


def stored(user_id: int) -> dict[str, list[str]]:
    """Everything a user has, row by row."""
    with admin() as conn:
        return {
            table: sorted(
                repr(row)
                for row in conn.execute(
                    sql.SQL("SELECT * FROM {} WHERE user_id = %s").format(sql.Identifier(table)),
                    (user_id,),
                )
            )
            for table in personal_tables()
        }


# --- Every route ---------------------------------------------------------------------------


def none(_ids: dict) -> list:
    return [("", {})]


# One case per route: given the identifiers to try, the requests to make, as
# (address after the route's own path, or a full address; arguments of the request).
# `AIMED` routes take an identifier: what answers for another user's must answer the same for one
# that does not exist.
AIMED = {
    "PATCH /api/channels/{channel_id}": lambda i: [
        (f"/api/channels/{i['channel']}", {"json": {"name": "taken"}}),
        (f"/api/channels/{i['channel']}", {"json": {"archived": True}}),
    ],
    "PUT /api/channels/{channel_id}/switch": lambda i: [
        (f"/api/channels/{i['channel']}/switch", {"json": {"on": False}})
    ],
    "GET /api/channels/{channel_id}/features": lambda i: [
        (f"/api/channels/{i['channel']}/features", {})
    ],
    "PATCH /api/channels/{channel_id}/features": lambda i: [
        (f"/api/channels/{i['channel']}/features", {"json": {"features": {"comments": False}}})
    ],
    "PATCH /api/accounts/{account_id}": lambda i: [
        (f"/api/accounts/{i['account']}", {"json": {"archived": True}})
    ],
    "POST /api/channels/{channel_id}/youtube": lambda i: [
        (
            f"/api/channels/{i['channel']}/youtube",
            {"json": {"youtube_url": "https://www.youtube.com/@another"}},
        )
    ],
    "POST /api/channels/{channel_id}/tiktok/connect": lambda i: [
        (f"/api/channels/{i['channel']}/tiktok/connect", {})
    ],
    "DELETE /api/accounts/{account_id}/tiktok": lambda i: [
        (f"/api/accounts/{i['tiktok']}/tiktok", {})
    ],
    "POST /api/channels/{channel_id}/google/connect": lambda i: [
        (f"/api/channels/{i['channel']}/google/connect", {})
    ],
    "DELETE /api/channels/{channel_id}/google": lambda i: [
        (f"/api/channels/{i['channel']}/google", {})
    ],
    "POST /api/channels/{channel_id}/revenue/connect": lambda i: [
        (f"/api/channels/{i['channel']}/revenue/connect", {})
    ],
    "POST /api/channels/{channel_id}/instagram": lambda i: [
        (f"/api/channels/{i['channel']}/instagram", {"json": {"token": "a-token"}})
    ],
    "DELETE /api/accounts/{account_id}/instagram": lambda i: [
        (f"/api/accounts/{i['instagram']}/instagram", {})
    ],
    "GET /api/channels/{channel_id}/rpm": lambda i: [(f"/api/channels/{i['channel']}/rpm", {})],
    "PUT /api/channels/{channel_id}/rpm": lambda i: [
        (
            f"/api/channels/{i['channel']}/rpm",
            {"json": {"currency": "USD", "video": {"low": "5", "high": "9"}}},
        )
    ],
    "GET /api/videos/{video_id}/reach": lambda i: [(f"/api/videos/{i['video']}/reach", {})],
    "GET /api/money": lambda i: [("/api/money", {"params": {"channel_id": i["channel"]}})],
    "GET /api/overview": lambda i: [("/api/overview", {"params": {"channel_id": i["channel"]}})],
    "GET /api/growth": lambda i: [("/api/growth", {"params": {"channel_id": i["channel"]}})],
    "GET /api/calendar": lambda i: [
        (
            "/api/calendar",
            {
                "params": {
                    "channel_id": i["channel"],
                    "start": "2020-01-01T00:00:00Z",
                    "end": "2020-02-01T00:00:00Z",
                }
            },
        )
    ],
    "GET /api/retention": lambda i: [("/api/retention", {"params": {"video_id": i["video"]}})],
    "GET /api/changes": lambda i: [("/api/changes", {"params": {"video_id": i["video"]}})],
    "GET /api/comments": lambda i: [("/api/comments", {"params": {"video_id": i["video"]}})],
    "GET /api/videos": lambda i: [("/api/videos", {"params": {"channel_id": i["channel"]}})],
    "GET /api/google/callback": lambda i: [
        ("/api/google/callback", {"params": {"state": i["google_state"], "error": "denied"}}),
        ("/api/google/callback", {"params": {"state": i["google_state"], "code": "a-code"}}),
    ],
    "GET /api/tiktok/callback": lambda i: [
        ("/api/tiktok/callback", {"params": {"state": i["tiktok_state"], "error": "denied"}}),
        ("/api/tiktok/callback", {"params": {"state": i["tiktok_state"], "code": "a-code"}}),
    ],
}


def plain(method_path: str, **arguments):
    path = method_path.split(" ", 1)[1]
    return lambda _ids: [(path, arguments)]


# Routes without an identifier: they answer with the caller's own data and change nothing else.
OWN = {
    route: plain(route, **arguments)
    for route, arguments in {
        "GET /api/openapi.json": {},
        "HEAD /api/openapi.json": {},
        "GET /api/docs": {},
        "HEAD /api/docs": {},
        "GET /api/health": {},
        "GET /api/auth/session": {},
        "POST /api/auth/google/start": {"json": {}},
        "GET /api/auth/google/callback": {"params": {"state": "x", "code": "x"}},
        "GET /api/tiktok": {},
        "POST /api/tiktok/connect": {},
        "GET /api/channels": {"params": {"include_archived": True}},
        "POST /api/channels": {"json": {"name": "Mine", "tiktok_url": "@shared"}},
        "GET /api/features": {},
        "GET /api/networks": {},
        "PUT /api/networks/{network}": {"json": {"on": False}},
        "POST /api/google/connect": {},
        "POST /api/channels/instagram": {"json": {"token": "a-token"}},
        "GET /api/connections": {},
        "PUT /api/connections/google": {"json": {"client_id": "x", "client_secret": "x"}},
        "POST /api/connections/google/file": {"content": b"{}"},
        "DELETE /api/connections/google": {},
        "PUT /api/connections/youtube": {"json": {"api_key": "x"}},
        "DELETE /api/connections/youtube": {},
        "POST /api/connections/setup/apis": {},
        "POST /api/connections/mailbox": {"json": {"user": "a@example.com", "password": "x"}},
        "DELETE /api/connections/mailbox": {},
        "PUT /api/connections/discord": {"json": {"time": "10:00"}},
        "DELETE /api/connections/discord": {},
        "POST /api/connections/discord/test": {"json": {}},
        "GET /api/summary": {},
        "GET /api/filter-channels": {},
        "GET /api/insights": {},
        "GET /api/search-terms": {},
        "GET /api/traffic": {},
        "POST /api/videos/refresh": {},
        "GET /api/emails": {},
        "GET /api/inbox-counts": {},
        "GET /api/account": {},
        "PUT /api/account/news": {"json": {"on": True}},
        "POST /api/account/export": {},
        # Erases the one who calls: after every route that needs their data.
        "POST /api/account/delete": {"json": {"confirm": "delete"}},
        "POST /api/account/sign-out-everywhere": {},
        # Last: it ends the session the walk is using.
        "POST /api/auth/sign-out": {},
    }.items()
}
OWN["PUT /api/networks/{network}"] = plain("PUT /api/networks/youtube", json={"on": False})
# The owner's alone: a guest is refused whatever the identifier, which the walk checks.
OWNER_ROUTES = {
    "GET /api/invitations": lambda i: [("/api/invitations", {})],
    "POST /api/invitations": lambda i: [("/api/invitations", {})],
    "DELETE /api/invitations/{invitation_id}": lambda i: [("/api/invitations/1", {})],
    "GET /api/people": lambda i: [("/api/people", {})],
    "DELETE /api/people/{person_id}": lambda i: [("/api/people/1", {})],
    "GET /api/updates": lambda i: [("/api/updates", {})],
    "PUT /api/limits": lambda i: [("/api/limits", {"json": {"channels": 9, "units": 9}})],
    "PUT /api/people/{person_id}/limits": lambda i: [
        ("/api/people/1/limits", {"json": {"channels": 9}})
    ],
}
# Answers 404 for every unknown address.
CATCH_ALL = {f"{method} /api/{{path:path}}" for method in ("GET", "POST", "PUT", "PATCH", "DELETE")}


def app_routes(client) -> set[str]:
    return {
        f"{method} {route.path}"
        for route in iter_route_contexts(client.app.routes)
        if route.path and route.path.startswith("/api")
        for method in route.methods
    }


def test_every_route_has_a_case(two_users):
    cases = set(AIMED) | set(OWN) | set(OWNER_ROUTES) | CATCH_ALL
    routes = app_routes(two_users["owner"][0])

    assert routes - cases == set(), "add a case for these routes"
    assert cases - routes == set(), "these cases are for routes that are gone"


def send(client, route: str, address: str, arguments: dict):
    method = route.split(" ", 1)[0]
    return client.request(method, address, **arguments)


def answer(response, ids: dict) -> tuple:
    """What a caller learns, with the identifiers they sent themselves taken out."""
    text = response.text + response.headers.get("location", "")
    for value in sorted((str(value) for value in ids.values()), key=len, reverse=True):
        text = text.replace(value, "<id>")
    return response.status_code, text


def assert_nothing_of(text: str, who: str, route: str) -> None:
    for mark in MARKS[who]:
        assert mark not in text, f"{route} shows the {who}'s data: {text[:300]}"


def walk(two_users, attacker: str, victim: str) -> None:
    client, _, _ = two_users[attacker]
    _, theirs, victim_id = two_users[victim]
    unknown = {key: f"no-such-state-{key}" if key.endswith("state") else UNKNOWN for key in theirs}
    before = stored(victim_id)

    for route, requests in AIMED.items():
        for tried, missing in zip(requests(theirs), requests(unknown), strict=True):
            first = send(client, route, *tried)
            second = send(client, route, *missing)

            assert first.status_code < 500, f"{route}: {first.text[:300]}"
            assert answer(first, theirs) == answer(second, unknown), (
                f"{route} tells somebody else's identifier from one that does not exist"
            )
            assert_nothing_of(first.text, victim, route)

    if attacker == "guest":
        for route, requests in OWNER_ROUTES.items():
            for address, arguments in requests(theirs):
                refused = send(client, route, address, arguments)
                assert refused.status_code == 403, route

    for route, requests in OWN.items():
        for address, arguments in requests(theirs):
            response = send(client, route, address, arguments)
            assert response.status_code < 500 or response.status_code == 502, (
                f"{route}: {response.text[:300]}"
            )
            assert_nothing_of(response.text, victim, route)

    assert stored(victim_id) == before, f"the {attacker} changed the {victim}'s data"


@contextlib.contextmanager
def without_row_security():
    """Only the queries of the code stand between two users."""
    tables = [sql.Identifier(name) for name in personal_tables()]
    with admin() as conn:
        for table in tables:
            conn.execute(sql.SQL("ALTER TABLE {} DISABLE ROW LEVEL SECURITY").format(table))
        try:
            yield
        finally:
            for table in tables:
                conn.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(table))


@pytest.mark.parametrize(("attacker", "victim"), [("guest", "owner"), ("owner", "guest")])
@pytest.mark.parametrize("barriers", [contextlib.nullcontext, without_row_security])
def test_no_route_reaches_another_users_data(two_users, attacker, victim, barriers):
    with barriers():
        walk(two_users, attacker, victim)


def test_the_cases_reach_real_rows(two_users):
    """The walk proves nothing if a case is wrong: with one's own identifiers it must find."""
    client, mine, _ = two_users["owner"]
    # Before the walk's own changes: one of them archives the channel.
    for route in ("GET /api/videos", "GET /api/channels", "GET /api/comments"):
        listed = send(client, route, route.split()[1], {})
        assert MARKS["owner"][0] in listed.text, route

    for route, requests in AIMED.items():
        if "callback" in route:
            continue
        for address, arguments in requests(mine):
            response = send(client, route, address, arguments)
            assert response.status_code != 404, f"{route}: {response.text[:300]}"


# --- The database alone ----------------------------------------------------------------------


def test_every_table_is_protected_or_listed(two_users):
    with admin() as conn:
        tables = {
            name: (enabled, forced, policies)
            for name, enabled, forced, policies in conn.execute(
                "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity, "
                "(SELECT count(*) FROM pg_policy p WHERE p.polrelid = c.oid) FROM pg_class c "
                "WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p')"
            )
        }
        views = conn.execute(
            "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace "
            "AND relkind IN ('v', 'm')"
        ).fetchall()

    assert {name for name, (enabled, _, _) in tables.items() if not enabled} == OPEN_TABLES
    for name in set(tables) - OPEN_TABLES:
        enabled, forced, policies = tables[name]
        assert forced and policies, name
    assert views == [], "a view needs security_invoker, and a test"
    # A personal table without a row here would not be tested at all.
    for who in MARKS:
        empty = [table for table, rows in stored(two_users[who][2]).items() if not rows]
        assert empty == [], f"seed a row for the {who} in these tables"


def count(conn, table: str) -> int:
    query = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))
    return conn.execute(query).fetchone()[0]


@pytest.mark.parametrize("user", [db.SYSTEM, ""])
def test_raw_sql_without_a_user_sees_and_adds_nothing(two_users, user):
    conn = database.connect()
    if user is db.SYSTEM:
        db.act_for(conn, db.SYSTEM)
    else:
        conn.execute("RESET viewflare.user_id")

    for table in [*personal_tables(), *SHARED_TABLES]:
        assert count(conn, table) == 0, table
    with pytest.raises((psycopg.errors.NotNullViolation, psycopg.errors.InsufficientPrivilege)):
        conn.execute("INSERT INTO channels (name) VALUES ('nobody')")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("INSERT INTO channels (user_id, name) VALUES (1, 'nobody')")
    for table in personal_tables():
        assert conn.execute(
            sql.SQL("DELETE FROM {}").format(sql.Identifier(table))
        ).rowcount == 0, table  # fmt: skip
    conn.close()


def test_no_user_can_add_move_or_touch_anothers_rows(two_users):
    owner_id, guest_id = two_users["owner"][2], two_users["guest"][2]
    theirs = two_users["owner"][1]
    before = stored(owner_id)
    conn = database.connect(guest_id)

    for table in personal_tables():
        name = sql.Identifier(table)
        rows = conn.execute(sql.SQL("SELECT user_id FROM {}").format(name)).fetchall()
        assert {row[0] for row in rows} == {guest_id}, table
        # Give a row away.
        with pytest.raises(
            (psycopg.errors.InsufficientPrivilege, psycopg.errors.ForeignKeyViolation)
        ):
            conn.execute(sql.SQL("UPDATE {} SET user_id = %s").format(name), (owner_id,))
        conn.execute(
            sql.SQL("DELETE FROM {} WHERE user_id = %s").format(name), (owner_id,)
        )  # fmt: skip
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(
            "INSERT INTO channels (user_id, name) VALUES (%s, 'planted')", (owner_id,)
        )  # fmt: skip
    # A row of mine under a parent of theirs.
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        conn.execute(
            "INSERT INTO accounts (channel_id, platform, handle) VALUES (%s, 'tiktok', '@x')",
            (theirs["channel"],),
        )
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        conn.execute(
            "INSERT INTO video_snapshots (video_id, taken_at) VALUES (%s, 1)", (theirs["video"],)
        )
    conn.close()

    assert stored(owner_id) == before


def test_only_the_owner_writes_the_server_settings(two_users):
    insert = "INSERT INTO server_settings (key, value, updated_at) VALUES ('k', 'v', now())"
    guest = database.connect(two_users["guest"][2])

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        guest.execute(insert)
    owner = database.connect(two_users["owner"][2])
    owner.execute(insert)

    assert guest.execute("UPDATE server_settings SET value = 'taken'").rowcount == 0
    assert guest.execute("DELETE FROM server_settings").rowcount == 0
    guest.close()
    owner.close()


def test_the_app_refuses_a_role_that_row_security_would_not_hold(two_users):
    with admin() as conn, pytest.raises(RuntimeError, match="read everybody"):
        roles.require_confined(conn)
    with psycopg.connect(database.APP_URL) as conn:
        roles.require_confined(conn)


def test_a_connection_never_keeps_the_previous_user(two_users):
    conn = database.connect(two_users["owner"][2])

    db.act_for(conn, db.SYSTEM)

    assert conn.execute("SELECT viewflare_user_id()").fetchone()[0] is None
    conn.close()
    with pytest.raises(TypeError), db.open_db(database.APP_URL, None):
        pass


# --- Work in the background and removals -------------------------------------------------


def test_one_users_failure_does_not_stop_the_others_jobs(two_users):
    seen = {}

    def work(conn):
        rows = conn.execute("SELECT name FROM channels").fetchall()
        seen[conn.user_id] = [row["name"] for row in rows]
        if conn.user_id == two_users["owner"][2]:
            raise RuntimeError("the owner's data is broken")

    Worker(database.APP_URL, "")._for_each_user(work)

    assert seen == {
        two_users["owner"][2]: ["alpha channel"],
        two_users["guest"][2]: ["bravo channel"],
    }


def test_the_refresh_of_one_user_leaves_the_other_alone(two_users, monkeypatch):
    owner_id, guest_id = two_users["owner"][2], two_users["guest"][2]
    with admin() as conn:  # only the guest is due
        conn.execute("DELETE FROM job_runs WHERE user_id = %s", (guest_id,))
    before = stored(owner_id)
    asked = []

    def one_channel(channel_ids, api_key):
        asked.extend(channel_ids)
        return {i: youtube.ChannelStats("uploads", 7) for i in channel_ids}

    monkeypatch.setattr(youtube, "fetch_channels", one_channel)
    monkeypatch.setattr(youtube, "fetch_uploads_page", lambda *_: ([], None))
    monkeypatch.setattr(youtube, "fetch_videos", lambda *_: {})
    Worker(database.APP_URL, "a-key").tick()

    assert asked == [SHARED_YOUTUBE]
    after = stored(owner_id)
    # The owner's own turn says when their next update is due, and nothing of the guest's.
    del after["update_turns"], before["update_turns"]
    assert after == before
    with admin() as conn:
        removed = conn.execute("SELECT user_id FROM videos WHERE removed_at IS NOT NULL").fetchall()
    assert removed == [(guest_id,)]


def test_removing_a_shared_channel_keeps_the_other_users(two_users):
    client, mine, guest_id = two_users["guest"]
    owner_id = two_users["owner"][2]
    before, own_before = stored(owner_id), stored(guest_id)

    for address in (
        f"/api/channels/{mine['channel']}/google",
        f"/api/accounts/{mine['tiktok']}/tiktok",
        f"/api/accounts/{mine['instagram']}/instagram",
    ):
        removed = client.delete(address)
        assert removed.status_code < 300, address
    archive = client.patch(f"/api/channels/{mine['channel']}", json={"archived": True})
    assert archive.status_code == 200
    assert stored(guest_id) != own_before
    with database.connect(guest_id) as conn:
        conn.execute("DELETE FROM accounts")
        conn.execute("DELETE FROM channels")

    assert stored(owner_id) == before


# --- One sign-in at a platform, shared by two users ------------------------------------------


def test_disconnecting_never_revokes_what_another_user_may_use(two_users, monkeypatch):
    revoked = []
    monkeypatch.setattr(google, "revoke_or_raise", lambda token: revoked.append("google"))
    monkeypatch.setattr(tiktok_api, "revoke_or_raise", lambda *args: revoked.append("tiktok"))
    vault = Vault(two_users["owner"][0].app.state.settings.secret_key)
    with admin() as conn:  # tokens that can be read, and need no renewal before a revocation
        conn.execute("UPDATE google_connections SET refresh_token = %s", (vault.encrypt("t"),))
        conn.execute(
            "UPDATE tiktok_connections SET access_token = %s, access_expires_at = %s",
            (vault.encrypt("t"), 2**40),
        )

    def disconnect(who: str) -> None:
        client, mine, _ = two_users[who]
        google_gone = client.delete(f"/api/channels/{mine['channel']}/google")
        tiktok_gone = client.delete(f"/api/accounts/{mine['tiktok']}/tiktok")
        assert google_gone.status_code < 300 and tiktok_gone.status_code < 300

    disconnect("guest")
    assert revoked == []  # the owner follows the same accounts
    disconnect("owner")  # the last one
    assert sorted(revoked) == ["google", "tiktok"]


# --- The migration -----------------------------------------------------------------------

THIS_MIGRATION = "20261230_2100_separate_user_data"


@pytest.fixture
def schema_owner(empty_database):
    """The URL of an empty database whose owner is no superuser, as on a managed server."""
    name = conninfo_to_dict(empty_database)["dbname"]
    role = f"{name}_owner"
    with psycopg.connect(database.ADMIN_URL, autocommit=True) as conn:
        conn.execute(f'DROP ROLE IF EXISTS "{role}"')
        conn.execute(f"CREATE ROLE \"{role}\" LOGIN CREATEROLE PASSWORD 'test-owner'")
        conn.execute(f'ALTER DATABASE "{name}" OWNER TO "{role}"')
    yield make_conninfo(empty_database, user=role, password="test-owner")
    with psycopg.connect(database.ADMIN_URL, autocommit=True) as conn:
        conn.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
        conn.execute(f'DROP ROLE IF EXISTS "{name}_app"')
        conn.execute(f'DROP ROLE "{role}"')


def older_database(url: str) -> db.Connection:
    """A database as the version before this one left it, with a channel and settings."""
    conn = db.connect(url)
    db.migrate(conn, [m for m in db.MIGRATIONS if m.name < THIS_MIGRATION])
    channel = conn.execute("INSERT INTO channels (name) VALUES ('Old') RETURNING id").fetchone()[0]
    conn.execute(
        "INSERT INTO accounts (channel_id, platform, platform_id) VALUES (%s, 'youtube', 'UC1')",
        (channel,),
    )
    conn.execute(
        "INSERT INTO app_settings (key, value, updated_at) VALUES "
        "('discord_webhook_url', 'mine', now()), ('google_client_id', 'server', now())"
    )
    return conn


@pytest.mark.parametrize("owner_signed_in", [True, False])
def test_the_rows_of_an_older_install_go_to_the_owner(schema_owner, owner_signed_in):
    conn = older_database(schema_owner)
    if owner_signed_in:
        conn.execute(
            "INSERT INTO users (email, hashed_password, is_superuser, is_verified) "
            "VALUES ('owner@example.com', '!', true, true)"
        )

    db.init_db(schema_owner, app_password=database.APP_PASSWORD)

    owner = conn.execute("SELECT id, email FROM users").fetchall()
    assert [row["email"] for row in owner] == [
        "owner@example.com" if owner_signed_in else "owner@localhost"
    ]
    assert conn.execute("SELECT name FROM channels").fetchall() == [], "forced on the owner too"
    db.act_for(conn, owner[0]["id"])
    assert [r[0] for r in conn.execute("SELECT name FROM channels")] == ["Old"]
    assert [r[0] for r in conn.execute("SELECT platform_id FROM accounts")] == ["UC1"]
    assert [r[0] for r in conn.execute("SELECT key FROM app_settings")] == ["discord_webhook_url"]
    assert [r[0] for r in conn.execute("SELECT key FROM server_settings")] == ["google_client_id"]
    conn.close()


def test_an_empty_database_gets_no_made_up_owner(schema_owner):
    db.init_db(schema_owner, app_password=database.APP_PASSWORD)
    db.init_db(schema_owner, app_password=database.APP_PASSWORD)  # and a restart

    with db.connect(schema_owner) as conn:
        assert conn.execute("SELECT count(*) FROM users").fetchone()[0] == 0
    name = conninfo_to_dict(schema_owner)["dbname"]
    app_url = make_conninfo(schema_owner, user=f"{name}_app", password=database.APP_PASSWORD)
    with psycopg.connect(app_url) as conn:
        roles.require_confined(conn)
