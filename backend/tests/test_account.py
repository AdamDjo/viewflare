"""My account: export, sign out everywhere, deletion, and what is erased by date.

Two users follow the same public channels and share a platform sign-in (see test_isolation).
"""

import io
import json
import zipfile
from datetime import UTC, datetime, timedelta

import database
import psycopg
import pytest
from fake_google import FakeGoogle
from test_accounts import GUEST, OWNER, browser, enter, invite
from test_isolation import (  # noqa: F401 - fixtures
    SHARED_YOUTUBE,
    admin,
    no_network,
    personal_tables,
    seed,
    settings,
    stored,
    two_users,
)

from viewflare.accounts import erasure, export
from viewflare.analytics import studio
from viewflare.channels import revocations
from viewflare.content import videos
from viewflare.core import db
from viewflare.core.config import Settings
from viewflare.core.vault import Vault
from viewflare.inbox import comments
from viewflare.jobs import scheduler, worker
from viewflare.platforms import google, tiktok_api, youtube

NOW = datetime.now(UTC)


def rows(query: str, *params) -> list[tuple]:
    with admin() as conn:
        return conn.execute(query, params or None).fetchall()


def change(query: str, *params) -> None:
    with admin() as conn:
        conn.execute(query, params or None)


def refresher(app_client) -> worker.Worker:
    current = app_client.app.state.settings
    return worker.Worker(current.database_url, "", current)


def usable_tokens(app_client, access_expires_at: int = 2**40) -> None:
    """Seeded tokens as they are really stored: encrypted."""
    vault = Vault(app_client.app.state.settings.secret_key)
    change("UPDATE google_connections SET refresh_token = %s", vault.encrypt("google-token"))
    change(
        "UPDATE tiktok_connections SET access_token = %s, refresh_token = %s, "
        "access_expires_at = %s",
        vault.encrypt("tiktok-access"),
        vault.encrypt("tiktok-refresh"),
        access_expires_at,
    )


class Networks:
    """Google and TikTok as far as revoking goes; `down` makes them unreachable."""

    def __init__(self, monkeypatch) -> None:
        self.down = False
        self.revoked: list[tuple[str, str]] = []
        monkeypatch.setattr(google, "revoke_or_raise", self.google)
        monkeypatch.setattr(tiktok_api, "revoke_or_raise", self.tiktok)

    def google(self, token: str) -> None:
        if self.down:
            raise google.GoogleError("Can't reach Google (URLError).")
        self.revoked.append(("google", token))

    def tiktok(self, key: str, secret: str, token: str) -> None:
        if self.down:
            raise tiktok_api.TikTokError("Can't reach TikTok (URLError).")
        self.revoked.append(("tiktok", token))


@pytest.fixture
def networks(monkeypatch):
    return Networks(monkeypatch)


def delete_account(client, confirm: str = "delete", **kwargs):
    return client.post("/api/account/delete", json={"confirm": confirm}, **kwargs)


def nothing_left(user_id: int) -> None:
    assert {table: found for table, found in stored(user_id).items() if found} == {}
    for table in ("sessions", "oauth_accounts"):
        assert rows(f"SELECT 1 FROM {table} WHERE user_id = %s", user_id) == []


# --- Deleting -------------------------------------------------------------------------------


def test_one_of_two_users_deletes_their_account(two_users, networks):  # noqa: F811
    owner, _, owner_id = two_users["owner"]
    guest, _, guest_id = two_users["guest"]
    usable_tokens(owner)
    kept = stored(owner_id)

    deleted = delete_account(guest)

    assert deleted.status_code < 300
    assert rows("SELECT 1 FROM users WHERE id = %s", guest_id) == []
    nothing_left(guest_id)
    assert stored(owner_id) == kept
    assert guest.get("/api/channels").status_code == 401
    # The owner follows the same accounts: their sign-ins must survive.
    assert networks.revoked == []
    assert rows("SELECT 1 FROM pending_revocations") == []

    assert delete_account(owner).status_code < 300
    assert sorted(networks.revoked) == [("google", "google-token"), ("tiktok", "tiktok-access")]
    assert rows("SELECT 1 FROM pending_revocations") == []


@pytest.mark.parametrize("confirm", ["", "yes", "delete everything"])
def test_deleting_needs_the_word_typed(two_users, confirm):  # noqa: F811
    guest, _, guest_id = two_users["guest"]
    before = stored(guest_id)

    refused = delete_account(guest, confirm)

    assert refused.status_code == 422
    assert stored(guest_id) == before


def test_another_page_cannot_delete_an_account(two_users):  # noqa: F811
    guest, _, guest_id = two_users["guest"]

    refused = delete_account(guest, headers={"origin": "https://evil.example"})

    assert refused.status_code == 403
    assert rows("SELECT 1 FROM users WHERE id = %s", guest_id) != []


def test_the_owner_deletes_their_account_and_the_server_stays_usable(
    two_users,  # noqa: F811
    networks,
    monkeypatch,
):
    owner, _, owner_id = two_users["owner"]
    guest, _, guest_id = two_users["guest"]
    for key in ("google_client_id", "imap_password"):
        change(
            "INSERT INTO server_settings (key, value, secret, updated_at) "
            "VALUES (%s, 'kept', false, now())",
            key,
        )
    kept = stored(guest_id)
    invite(owner)

    assert delete_account(owner).status_code < 300

    nothing_left(owner_id)
    assert rows("SELECT 1 FROM invitations WHERE created_by = %s", owner_id) == []
    assert rows("SELECT key FROM server_settings") == [("google_client_id",)]
    assert rows("SELECT email, name, is_superuser FROM users WHERE id = %s", owner_id) == [
        ("owner@localhost", None, True)
    ]
    assert stored(guest_id) == kept
    assert guest.get("/api/channels").status_code == 200
    assert owner.get("/api/channels").status_code == 401
    # The same address takes the empty place again, with nothing in it.
    again = browser(owner.app.state.settings)
    google_sign_in = FakeGoogle(monkeypatch)
    assert enter(again, google_sign_in, OWNER) == "/#/"
    assert again.get("/api/channels").json() == []
    assert rows("SELECT id FROM users WHERE is_superuser") == [(owner_id,)]


def test_local_mode_erases_everything_and_keeps_working(tmp_path, networks):
    local = Settings(database_url=database.URL, data_dir=tmp_path)
    client = browser(local)
    with client:
        seed(database.OWNER, "owner")

        assert delete_account(client).json() == {"deleted": True}

        nothing_left(database.OWNER)
        assert client.get("/api/channels").json() == []
        added = client.post(
            "/api/channels", json={"name": "Fresh", "tiktok_url": "https://www.tiktok.com/@fresh"}
        )
        assert added.status_code < 300, added.text


@pytest.mark.parametrize("who", ["guest", "owner"])
def test_a_refresh_running_during_the_deletion_brings_nothing_back(
    two_users,  # noqa: F811
    monkeypatch,
    who,
):
    client, _, user_id = two_users[who]
    change("UPDATE tiktok_connections SET access_token = 'x', refresh_token = 'x'")
    deleted = []

    def fetch_while_being_erased(video_ids, api_key):
        deleted.append(delete_account(client).status_code)
        late = youtube.YouTubeVideo("new-video", "Late", "2026-12-01T00:00:00Z", None, 1, 1, 1, 1)
        return {"new-video": late}

    monkeypatch.setattr(
        youtube,
        "fetch_channels",
        lambda ids, key: {i: youtube.ChannelStats("uploads", 5) for i in ids},
    )
    monkeypatch.setattr(youtube, "fetch_uploads_page", lambda *_: (["new-video"], None))
    monkeypatch.setattr(youtube, "fetch_videos", fetch_while_being_erased)

    def work(conn):
        if conn.user_id == user_id:
            videos.refresh_youtube_videos(conn, "a-key")

    refresher(client)._for_each_user(work)

    assert deleted == [204]
    nothing_left(user_id)


# --- Revoking --------------------------------------------------------------------------------


def only_the_guest_keeps_their_sign_ins(two_users):  # noqa: F811
    change("DELETE FROM google_connections WHERE user_id = %s", two_users["owner"][2])
    change("DELETE FROM tiktok_connections WHERE user_id = %s", two_users["owner"][2])


def test_a_network_that_is_down_is_asked_again(two_users, networks):  # noqa: F811
    owner, _, _ = two_users["owner"]
    guest, _, guest_id = two_users["guest"]
    only_the_guest_keeps_their_sign_ins(two_users)
    usable_tokens(owner)
    networks.down = True

    assert delete_account(guest).status_code < 300

    nothing_left(guest_id)  # the data does not wait for the network
    assert len(rows("SELECT 1 FROM pending_revocations")) == 2
    job = refresher(owner)
    job.erase(NOW + timedelta(minutes=30))  # too soon to ask again
    networks.down = False
    job.erase(NOW + timedelta(minutes=31))
    assert networks.revoked == []
    job.erase(NOW + timedelta(hours=2))

    assert sorted(networks.revoked) == [("google", "google-token"), ("tiktok", "tiktok-access")]
    assert rows("SELECT 1 FROM pending_revocations") == []
    assert rows("SELECT outcome FROM erasure_log WHERE kind = 'sign_in'") == [("revoked",)] * 2


def test_an_expired_tiktok_token_is_renewed_and_the_new_one_kept(
    two_users,  # noqa: F811
    networks,
    monkeypatch,
):
    owner, _, _ = two_users["owner"]
    guest, _, _ = two_users["guest"]
    only_the_guest_keeps_their_sign_ins(two_users)
    usable_tokens(owner, access_expires_at=0)
    used = []

    def refresh(key, secret, token):
        used.append(token)
        return tiktok_api.Tokens(f"access-{len(used)}", 3600, f"refresh-{len(used)}", 9, "s", "o")

    monkeypatch.setattr(tiktok_api, "refresh", refresh)
    monkeypatch.setattr(tiktok_api, "revoke_or_raise", lambda *args: (_ for _ in ()).throw(
        tiktok_api.TikTokError("down")
    ))  # fmt: skip

    delete_account(guest)

    vault = Vault(owner.app.state.settings.secret_key)
    ((token,),) = rows("SELECT refresh_token FROM pending_revocations WHERE platform = 'tiktok'")
    assert (used, vault.decrypt(token)) == (["tiktok-refresh"], "refresh-1")


def test_after_seven_days_the_token_is_erased_all_the_same(two_users, networks):  # noqa: F811
    owner, _, _ = two_users["owner"]
    guest, _, _ = two_users["guest"]
    only_the_guest_keeps_their_sign_ins(two_users)
    usable_tokens(owner)
    networks.down = True
    delete_account(guest)
    job = refresher(owner)

    job.erase(NOW + timedelta(days=6))
    assert len(rows("SELECT 1 FROM pending_revocations")) == 2
    job.erase(NOW + timedelta(days=7, minutes=1))

    assert rows("SELECT 1 FROM pending_revocations") == []
    assert rows("SELECT outcome FROM erasure_log WHERE kind = 'sign_in'") == [("gave_up",)] * 2
    assert networks.revoked == []


def test_a_sign_in_connected_again_meanwhile_is_not_revoked(two_users, networks):  # noqa: F811
    owner, _, owner_id = two_users["owner"]
    guest, _, _ = two_users["guest"]
    only_the_guest_keeps_their_sign_ins(two_users)
    usable_tokens(owner)
    networks.down = True
    delete_account(guest)
    change(
        "INSERT INTO google_connections (user_id, account_id, refresh_token, scope) "
        "SELECT user_id, id, 'new', 's' FROM accounts WHERE user_id = %s AND platform_id = %s",
        owner_id,
        SHARED_YOUTUBE,
    )
    networks.down = False

    refresher(owner).erase(NOW + timedelta(hours=2))

    assert [network for network, _ in networks.revoked] == ["tiktok"]
    assert rows("SELECT 1 FROM pending_revocations") == []


def test_a_refused_connection_of_someone_else_does_not_stop_the_revocation(
    two_users,  # noqa: F811
    networks,
):
    owner, _, owner_id = two_users["owner"]
    guest, _, _ = two_users["guest"]
    usable_tokens(owner)
    change("UPDATE google_connections SET needs_reconnect = true WHERE user_id = %s", owner_id)

    delete_account(guest)

    assert ("google", "google-token") in networks.revoked


def test_a_token_still_to_revoke_is_dropped_after_seven_days_without_the_secret_key(
    two_users,  # noqa: F811
    networks,
):
    owner, _, _ = two_users["owner"]
    guest, _, _ = two_users["guest"]
    only_the_guest_keeps_their_sign_ins(two_users)
    usable_tokens(owner)
    networks.down = True
    delete_account(guest)

    with db.open_db(database.APP_URL, db.SYSTEM) as conn:
        revocations.attempt(conn, Settings(secret_key=None), now=NOW + timedelta(days=8))

    assert rows("SELECT 1 FROM pending_revocations") == []


def test_what_is_still_to_revoke_names_nobody_and_no_user_reads_it(
    two_users,  # noqa: F811
    networks,
):
    owner, _, owner_id = two_users["owner"]
    guest, _, _ = two_users["guest"]
    only_the_guest_keeps_their_sign_ins(two_users)
    usable_tokens(owner)
    networks.down = True
    delete_account(guest)

    kept = json.dumps(rows("SELECT * FROM pending_revocations"), default=str)
    for named in (SHARED_YOUTUBE, "shared-open-id", "guest@example.com", "google-token"):
        assert named not in kept
    conn = database.connect(owner_id)
    assert conn.execute("SELECT 1 FROM pending_revocations").fetchall() == []
    assert conn.execute("DELETE FROM pending_revocations").rowcount == 0
    conn.close()


def test_the_erasures_run_with_the_automatic_refresh_off(two_users, monkeypatch):  # noqa: F811
    owner, _, _ = two_users["owner"]
    assert not owner.app.state.settings.auto_refresh
    monkeypatch.setattr(worker, "START_DELAY_SECONDS", 0)
    job = refresher(owner)
    ran, fetched = [], []
    monkeypatch.setattr(job, "erase", lambda: (ran.append(True), job.stopping.set()))
    monkeypatch.setattr(scheduler, "due_jobs", lambda *args: fetched.append(True) or [])

    job.run_forever()

    assert (ran, fetched) == ([True], [])


# --- A removed guest --------------------------------------------------------------------------


def remove_guest(two_users) -> str:  # noqa: F811
    owner, _, _ = two_users["owner"]
    guest_id = two_users["guest"][2]
    removed = owner.delete(f"/api/people/{guest_id}")
    assert removed.status_code == 200
    (person,) = owner.get("/api/people").json()["people"]
    return person["erased_at"]


@pytest.mark.parametrize(("days", "kept"), [(6, True), (8, False)])
def test_a_removed_guest_invited_again(two_users, networks, monkeypatch, days, kept):  # noqa: F811
    owner, _, _ = two_users["owner"]
    guest_id = two_users["guest"][2]
    usable_tokens(owner)
    before = stored(guest_id)
    erased_at = datetime.fromisoformat(remove_guest(two_users))
    assert timedelta(days=6, hours=23) < erased_at - datetime.now(UTC) <= timedelta(days=7)

    refresher(owner).erase(NOW + timedelta(days=days))
    back = browser(owner.app.state.settings)
    assert enter(back, FakeGoogle(monkeypatch), GUEST, invite(owner)) == "/#/"

    ((new_id, removed_at),) = rows(
        "SELECT id, removed_at FROM users WHERE email = 'guest@example.com'"
    )
    assert removed_at is None
    if kept:
        assert (new_id, stored(guest_id)) == (guest_id, before)
    else:
        assert new_id != guest_id
        nothing_left(guest_id)
        assert back.get("/api/channels").json() == []
        assert rows("SELECT kind FROM erasure_log") == [("guest",)]


def test_only_removed_guests_are_erased_by_date(two_users):  # noqa: F811
    owner, _, owner_id = two_users["owner"]
    guest_id = two_users["guest"][2]
    before = stored(owner_id), stored(guest_id)

    refresher(owner).erase(NOW + timedelta(days=400))

    assert (stored(owner_id), stored(guest_id)) == before


def test_the_owner_sees_what_was_erased_and_a_guest_does_not(two_users):  # noqa: F811
    owner, _, _ = two_users["owner"]
    guest, _, _ = two_users["guest"]
    change("INSERT INTO erasure_log (kind, outcome, happened_at) VALUES ('guest', 'erased', now())")

    (line,) = owner.get("/api/account").json()["erasures"]
    assert set(line) == {"kind", "outcome", "happened_at"}
    assert guest.get("/api/account").json()["erasures"] == []


# --- Disconnecting ---------------------------------------------------------------------------

PRIVATE_YOUTUBE = (
    "video_reach_days",
    "video_studio_stats",
    "revenue_access",
    "revenue_days",
    "money_syncs",
    "scheduled_videos",
    "schedule_syncs",
    "comments_to_answer",
    "traffic_syncs",
    "traffic_fetches",
    "traffic_views",
    "retention_syncs",
    "retention_curves",
    "search_term_syncs",
    "search_term_fetches",
    "search_terms",
    "channel_analytics_syncs",
    "channel_analytics_days",
    "reach_source_jobs",
    "video_reach_source_days",
    "launch_history_days",
    "launch_history_syncs",
)


def test_disconnecting_youtube_erases_what_only_its_owner_sees(
    two_users,  # noqa: F811
    networks,
):
    client, mine, user_id = two_users["guest"]
    public = stored(user_id)
    waiting = youtube.CommentThread(
        comment_id="late",
        author="Viewer",
        author_channel_id="viewer",
        text="When?",
        published_at="2026-12-01T00:00:00Z",
        likes=0,
        reply_total=0,
        reply_authors=(),
    )

    removed = client.delete(f"/api/channels/{mine['channel']}/google")
    assert removed.status_code == 200

    left = stored(user_id)
    assert {table: left[table] for table in PRIVATE_YOUTUBE if left[table]} == {}
    assert left["videos"] and left["video_snapshots"] and left["accounts"]
    assert len(left["channel_rpm"]) == len(public["channel_rpm"])
    # A sync that was running cannot bring the figures back.
    conn = database.connect(user_id)
    studio._store_reach(conn, mine["account"], "")
    studio._write_stats(conn, mine["account"], {"shared-video": (1.0, 2, 3.0)})
    # Neither can the public API key read the comments to answer again.
    comments._store(conn, mine["account"], {"shared-video": [waiting]}, ["shared-video"])
    assert comments.sync_all(conn, "api-key") == []
    conn.close()
    assert stored(user_id)["video_studio_stats"] == []
    assert stored(user_id)["comments_to_answer"] == []
    assert rows("SELECT comments_stopped FROM accounts WHERE id = %s", mine["account"]) == [(True,)]


def test_disconnecting_instagram_erases_what_only_its_owner_sees(two_users):  # noqa: F811
    client, mine, user_id = two_users["guest"]
    change(
        "INSERT INTO videos (user_id, account_id, platform_id, title, published_at, synced_at, "
        "views, likes, reach, shares, saves, avg_watch_seconds, insights_at) "
        "VALUES (%s, %s, 'post', 'Post', now(), now(), 1, 2, 3, 4, 5, 6, now())",
        user_id,
        mine["instagram"],
    )
    change(
        "INSERT INTO video_snapshots (user_id, video_id, taken_at, views, reach, shares, saves) "
        "SELECT user_id, id, 1, 1, 3, 4, 5 FROM videos WHERE platform_id = 'post'"
    )

    removed = client.delete(f"/api/accounts/{mine['instagram']}/instagram")
    assert removed.status_code == 200

    assert rows(
        "SELECT views, likes, reach, shares, saves, avg_watch_seconds, insights_at FROM videos "
        "WHERE platform_id = 'post'"
    ) == [(1, 2, None, None, None, None, None)]
    assert rows(
        "SELECT s.views, s.reach, s.shares, s.saves FROM video_snapshots s "
        "JOIN videos v ON v.id = s.video_id WHERE v.platform_id = 'post'"
    ) == [(1, None, None, None)]


# --- Sign out everywhere and news -------------------------------------------------------------


def test_signing_out_everywhere_ends_every_session_of_that_person_only(
    two_users,  # noqa: F811
    monkeypatch,
):
    owner, _, _ = two_users["owner"]
    guest, _, guest_id = two_users["guest"]
    phone = browser(owner.app.state.settings)
    assert enter(phone, FakeGoogle(monkeypatch), GUEST) == "/#/"

    assert guest.post("/api/account/sign-out-everywhere").status_code < 300

    assert rows("SELECT 1 FROM sessions WHERE user_id = %s", guest_id) == []
    assert guest.get("/api/channels").status_code == 401
    assert phone.get("/api/channels").status_code == 401
    assert owner.get("/api/channels").status_code == 200


def test_news_is_off_until_chosen_and_the_date_is_kept(two_users):  # noqa: F811
    guest, _, _ = two_users["guest"]
    assert guest.get("/api/account").json()["news"] == {"on": False, "chosen_at": None}

    chosen = guest.put("/api/account/news", json={"on": True}).json()

    assert chosen["on"] is True and chosen["chosen_at"]
    assert two_users["owner"][0].get("/api/account").json()["news"]["on"] is False


def test_local_mode_has_no_news_and_no_session_to_end(tmp_path):
    with browser(Settings(database_url=database.URL, data_dir=tmp_path)) as client:
        assert client.get("/api/account").json()["news"] is None
        assert client.put("/api/account/news", json={"on": True}).status_code == 404
        assert client.post("/api/account/sign-out-everywhere").status_code == 404
        assert client.post("/api/account/export").status_code == 200


# --- Export ----------------------------------------------------------------------------------


def test_every_table_and_column_is_exported_or_left_out_on_purpose():
    with admin() as conn:
        found: dict[str, set[str]] = {}
        for table, column in conn.execute(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = 'public'"
        ):
            found.setdefault(table, set()).add(column)

    assert set(export.EXPORTED) | export.LEFT_OUT_TABLES == set(found), (
        "add the table to EXPORTED or LEFT_OUT_TABLES in accounts/export.py"
    )
    assert not set(export.EXPORTED) & export.LEFT_OUT_TABLES
    assert not export.LEFT_OUT_TABLES & set(erasure.OWNED_ROOTS) - {
        "google_oauth_states",
        "tiktok_oauth_states",
    }
    for table, columns in export.EXPORTED.items():
        given = {column.partition(":")[0] for column in columns}
        left_out = export.LEFT_OUT.get(table, export.ALWAYS_LEFT_OUT)
        assert not given & left_out, table
        assert found[table] - given - left_out == set(), f"decide about these columns of {table}"
        assert given <= found[table], table


def test_every_personal_table_is_exported_or_a_sign_in_in_progress():
    assert set(personal_tables()) - set(export.EXPORTED) == {
        "google_oauth_states",
        "tiktok_oauth_states",
    }


PLANTED = (
    "UPDATE google_connections SET refresh_token = 'PLANTED-1', access_token = 'PLANTED-2', "
    "reporting_job_id = 'PLANTED-3', reach_after = 'PLANTED-4'",
    "UPDATE tiktok_connections SET access_token = 'PLANTED-5', refresh_token = 'PLANTED-6', "
    "open_id = 'PLANTED-7'",
    "UPDATE instagram_connections SET access_token = 'PLANTED-8'",
    "UPDATE app_settings SET value = 'PLANTED-9'",
    "INSERT INTO app_settings (user_id, key, value, secret, updated_at) "
    "SELECT id, 'other_secret', 'PLANTED-10', true, now() FROM users",
    "INSERT INTO server_settings (key, value, secret, updated_at) "
    "VALUES ('youtube_api_key', 'PLANTED-11', true, now())",
    "UPDATE google_oauth_states SET code_verifier = 'PLANTED-12'",
    "UPDATE tiktok_oauth_states SET code_verifier = 'PLANTED-13'",
    "UPDATE users SET hashed_password = 'PLANTED-14'",
    "UPDATE oauth_accounts SET access_token = 'PLANTED-15', refresh_token = 'PLANTED-16', "
    "account_id = 'PLANTED-' || id",
    "UPDATE reach_source_jobs SET job_id = 'PLANTED-17', reach_after = 'PLANTED-18'",
)


def test_an_export_holds_the_persons_data_and_no_secret(two_users):  # noqa: F811
    owner, _, owner_id = two_users["owner"]
    invite(owner)
    for statement in PLANTED:
        change(statement)
    change(
        "INSERT INTO app_settings (user_id, key, value, secret, updated_at) "
        "VALUES (%s, 'discord_time', '09:30', false, now())",
        owner_id,
    )
    secrets = [value for (value,) in rows("SELECT token FROM sessions")]
    secrets += [value for (value,) in rows("SELECT token_hash FROM invitations")]

    response = owner.post("/api/account/export")

    assert response.status_code == 200
    assert response.headers["content-disposition"] == 'attachment; filename="viewflare-export.json"'
    assert response.headers["cache-control"] == "no-store"
    text = response.text
    assert "PLANTED" not in text
    assert not [secret for secret in secrets if secret in text]
    assert "bravo" not in text and "2222222" not in text  # the other person's
    tables = json.loads(text)["tables"]
    assert set(tables) == set(export.EXPORTED)
    assert [row["email"] for row in tables["users"]] == ["owner@example.com"]
    assert [row["value"] for row in tables["app_settings"]] == ["09:30"]
    for table, found in tables.items():
        assert found, f"nothing exported from {table}"
    assert tables["retention_curves"][0]["points"] == [[0.5, 0.5, 1.0]]


def test_a_large_export_is_zipped(two_users, monkeypatch):  # noqa: F811
    monkeypatch.setattr(export, "ZIP_ABOVE_BYTES", 100)
    monkeypatch.setattr(export, "BATCH", 2)
    owner, _, _ = two_users["owner"]

    response = owner.post("/api/account/export")

    assert response.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        content = json.loads(archive.read("viewflare-export.json"))
    assert content["tables"]["videos"]


def test_an_export_is_given_once_a_minute_to_each_person(two_users):  # noqa: F811
    owner, _, owner_id = two_users["owner"]
    guest, _, _ = two_users["guest"]
    assert owner.post("/api/account/export").status_code == 200

    assert owner.post("/api/account/export").status_code == 429
    assert guest.post("/api/account/export").status_code == 200
    conn = database.connect(owner_id)
    assert export.claim(conn, datetime.now(UTC) + timedelta(minutes=2)) is True
    conn.close()


def test_the_revocation_queue_refuses_an_unknown_network():
    conn = database.connect()
    with pytest.raises(psycopg.errors.CheckViolation):
        revocations.queue(conn, "key", "myspace", "a", "t")
    conn.close()


def test_without_a_user_nothing_is_added_for_anyone():
    with db.open_db(database.APP_URL, db.SYSTEM) as conn:
        assert conn.execute("SELECT 1 FROM pending_revocations").fetchall() == []
