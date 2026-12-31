"""What one person may use of the server: channels, YouTube units a day, and the Refresh
button. The owner is user 1 and has no limit; the guest is user 2."""

import threading
import time
from datetime import UTC, datetime, timedelta

import database
import psycopg
import pytest
from fake_google import FakeGoogle
from test_accounts import GUEST as GUEST_PERSON
from test_accounts import OWNER as OWNER_PERSON
from test_accounts import browser, enter, invite
from test_videos import LORE, RAID, FakeYouTube, add_channel, make_client, video_item

from viewflare.analytics import studio
from viewflare.channels import records
from viewflare.content import videos
from viewflare.core import limits, switch
from viewflare.core.config import Settings
from viewflare.inbox import comments
from viewflare.jobs import scheduler, state, worker
from viewflare.platforms import google, youtube

GUEST = 2
EXTRA = "UCextrachannel0000000000"


def video(name: str, **stats: str) -> dict:
    return video_item(name, "2026-01-01T00:00:00Z", **{"viewCount": "100", **stats})


@pytest.fixture
def fake(monkeypatch):
    api = FakeYouTube({LORE: [video("lore")], RAID: [video("raid")], EXTRA: []})
    monkeypatch.setattr(youtube, "get_json", api)
    return api


@pytest.fixture
def add_person():
    """Another guest than the one of `settings`, straight into the database."""

    def add(email: str = "guest@example.com") -> int:
        with database.db.open_db(database.URL, database.db.SYSTEM) as conn:
            return conn.execute(
                "INSERT INTO users (email, hashed_password, is_verified) "
                "VALUES (%s, '!', true) RETURNING id",
                (email,),
            ).fetchone()[0]

    return add


@pytest.fixture
def guest(add_person):
    add_person()
    conn = database.connect(GUEST)
    yield conn
    conn.close()


@pytest.fixture
def owner():
    conn = database.connect()
    yield conn
    conn.close()


def limit(conn, user: int = GUEST, *, channels: int | None = None, units: int | None = None):
    """Set a guest's own limits, as the owner would."""
    with database.db.open_db(database.URL, database.db.SYSTEM) as admin:
        assert limits.set_personal(admin, user, channels, units)


def channel_of(conn, platform_id: str | None, name: str = "g") -> int:
    channel = conn.execute(
        "INSERT INTO channels (name) VALUES (%s) RETURNING id", (name,)
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO accounts (channel_id, platform, platform_id) VALUES (%s, 'youtube', %s)",
        (channel, platform_id),
    )
    return channel


def spend(conn, units: int) -> None:
    conn.execute(
        "INSERT INTO user_api_usage (platform, day, units) VALUES ('youtube', %s, %s) "
        "ON CONFLICT (user_id, platform, day) DO UPDATE SET units = excluded.units",
        (limits.quota_day(), units),
    )


def server_spent(conn, units: int) -> None:
    conn.execute(
        "INSERT INTO api_usage (platform, day, units) VALUES ('youtube', %s, %s) "
        "ON CONFLICT (platform, day) DO UPDATE SET units = excluded.units",
        (limits.quota_day(), units),
    )


def one(conn, query: str, *params):
    return conn.execute(query, params or None).fetchone()[0]


# --- The quota day ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("now", "reset"),
    [
        ((2026, 1, 15, 7, 59), (2026, 1, 15, 8)),  # winter: midnight is 08:00 UTC
        ((2026, 1, 15, 8, 0), (2026, 1, 16, 8)),
        ((2026, 7, 15, 6, 59), (2026, 7, 15, 7)),  # summer: 07:00 UTC
        ((2026, 7, 15, 7, 0), (2026, 7, 16, 7)),
        ((2026, 3, 8, 12, 0), (2026, 3, 9, 7)),  # the night clocks go forward
        ((2026, 11, 1, 12, 0), (2026, 11, 2, 8)),  # and back
    ],
)
def test_the_day_starts_again_at_midnight_in_california(now, reset):
    assert limits.next_reset(datetime(*now, tzinfo=UTC)) == datetime(*reset, tzinfo=UTC)


@pytest.mark.parametrize("month", [1, 7])
def test_a_new_day_gives_the_units_back(guest, monkeypatch, month):
    class Clock(datetime):
        at = datetime(2026, month, 15, 6, 30, tzinfo=UTC)

        @classmethod
        def now(cls, tz=None):
            return cls.at.astimezone(tz)

    monkeypatch.setattr(limits, "datetime", Clock)
    spend(guest, limits.DEFAULT_UNITS)
    assert limits.paused(guest)

    Clock.at = limits.next_reset()

    assert limits.left(guest) == limits.DEFAULT_UNITS


# --- One person at their limit, next to one who is not ----------------------------------------


def test_a_person_at_their_limit_waits_alone_and_sees_no_error(tmp_path, fake, owner, guest):
    add_channel(tmp_path, "Lore", LORE)
    channel_of(guest, RAID)
    limit(guest, units=0)

    worker.Worker(database.APP_URL, "test-key").tick()

    assert one(owner, "SELECT count(*) FROM videos") == 1
    assert one(guest, "SELECT count(*) FROM videos") == 0
    assert one(guest, "SELECT videos_error FROM accounts") is None
    run = scheduler.last_run(guest)
    assert (run["ok"], run["message"]) == (True, "YouTube updates are paused for now.")
    # Nothing was read for them: the owner's three calls only.
    assert fake.calls == ["channels", "playlistItems", "videos"]


def test_the_owner_has_no_limit(owner):
    spend(owner, 100_000)
    assert limits.left(owner) is None
    assert not limits.paused(owner)
    assert limits.refresh_again_at(owner) is None


def test_a_server_budget_spent_is_not_an_error_for_a_guest(tmp_path, fake, owner, guest):
    add_channel(tmp_path, "Lore", LORE)
    channel_of(guest, RAID)
    server_spent(owner, limits.REFRESH_BUDGET)

    worker.Worker(database.APP_URL, "test-key").tick()

    assert fake.calls == []
    assert one(guest, "SELECT videos_error FROM accounts") is None
    assert scheduler.last_run(guest)["ok"] is True
    assert "quota is used up" in one(owner, "SELECT videos_error FROM accounts")


def test_the_budget_running_out_during_a_refresh_leaves_no_error(tmp_path, fake, owner, guest):
    channel_of(guest, RAID)
    server_spent(owner, limits.REFRESH_BUDGET - 1)  # room for the channels call only

    worker.Worker(database.APP_URL, "test-key").tick()

    assert one(guest, "SELECT videos_error FROM accounts") is None
    assert scheduler.last_run(guest)["ok"] is True


def test_a_large_library_is_read_as_far_as_the_day_allows(tmp_path, fake, guest):
    fake.uploads[LORE] = [video(f"v{number:03}") for number in range(120)]
    channel_of(guest, LORE)
    limit(guest, units=5)  # one call for the channel, two list pages, two of videos

    worker.Worker(database.APP_URL, "test-key").tick()

    assert one(guest, "SELECT count(*) FROM videos") == 100
    assert one(guest, "SELECT videos_listed_at FROM accounts") is None
    assert len(fake.calls) == 5

    limit(guest, units=500)
    database.let_time_pass()
    guest.execute("UPDATE job_runs SET started_at = now() - interval '1 day'")
    worker.Worker(database.APP_URL, "test-key").tick()

    assert one(guest, "SELECT count(*) FROM videos") == 120


def test_a_list_cut_short_removes_nothing(tmp_path, fake, guest):
    fake.uploads[LORE] = [video(f"v{number:03}") for number in range(120)]
    channel_of(guest, LORE)
    worker.Worker(database.APP_URL, "test-key").tick()
    database.let_time_pass()
    guest.execute("UPDATE job_runs SET started_at = now() - interval '1 day'")
    spend(guest, limits.DEFAULT_UNITS - 2)  # the channel and one page of three

    worker.Worker(database.APP_URL, "test-key").tick()

    assert one(guest, "SELECT count(*) FROM videos WHERE removed_at IS NULL") == 120


def test_comments_wait_without_an_error(fake, guest):
    channel_of(guest, LORE)
    account = one(guest, "SELECT id FROM accounts")
    guest.execute(
        "INSERT INTO videos (account_id, platform_id, title, published_at, synced_at, comments) "
        "VALUES (%s, 'lore', 't', now(), now(), 3)",
        (account,),
    )
    limit(guest, units=0)

    assert comments.sync_all(guest, "test-key") == []

    assert fake.calls == []
    assert one(guest, "SELECT comments_error FROM accounts") is None
    assert one(guest, "SELECT comments_synced_at FROM accounts") is None


def test_updates_are_spread_over_the_day_within_a_small_limit(tmp_path, fake, guest):
    channel_of(guest, LORE)
    assert scheduler.interval(guest) == scheduler.INTERVAL

    limit(guest, units=12)

    assert scheduler.interval(guest) > scheduler.INTERVAL
    limit(guest, units=0)
    assert scheduler.interval(guest) <= timedelta(days=1)


# --- A tight day ------------------------------------------------------------------------------


def test_on_a_tight_day_whoever_used_more_than_a_share_waits(owner, guest):
    limit(guest, units=8_000)
    spend(guest, 5_000)
    assert limits.left(guest) == 3_000

    server_spent(owner, limits.TIGHT)

    assert limits.paused(guest)  # two people: an equal share is 4,500
    spend(guest, 100)
    assert limits.left(guest) == limits.REFRESH_BUDGET - limits.TIGHT
    assert limits.refresh_again_at(guest) == limits.next_reset()


def test_each_round_serves_first_whoever_used_least(owner, add_person, guest):
    other = add_person("other@example.com")
    spend(guest, 40)
    spend(owner, 90)
    seen = []

    worker.Worker(database.APP_URL)._for_each_user(lambda conn: seen.append(conn.user_id))

    assert seen == [other, GUEST, database.OWNER]


def test_equals_still_take_turns():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    used = dict.fromkeys([1, 2, 3], 0)
    later = now + timedelta(hours=1)
    assert worker.turn_order([1, 2, 3], used, now) != worker.turn_order([1, 2, 3], used, later)


# --- Channels ---------------------------------------------------------------------------------


def found(platform_id: str) -> youtube.YouTubeChannel:
    return youtube.YouTubeChannel(platform_id, "Name", "", None, None, None)


def test_two_additions_at_once_cannot_both_take_the_last_place(guest):
    limit(guest, channels=1)
    outcomes = []

    def add(platform_id: str) -> None:
        conn = database.connect(GUEST)
        try:
            records.create(conn, "c", None, found(platform_id), None, None)
            outcomes.append("added")
        except limits.Reached:
            outcomes.append("refused")
        finally:
            conn.close()

    threads = [threading.Thread(target=add, args=(name,)) for name in (LORE, RAID)]
    # Both wait for the user's lock before either counts.
    with guest.transaction():
        database.db.lock(guest, f"viewflare.channels.{GUEST}")
        for thread in threads:
            thread.start()
        waiting = "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted"
        until = time.monotonic() + 20
        while one(guest, waiting) < 2 and time.monotonic() < until:
            time.sleep(0.05)
    for thread in threads:
        thread.join(timeout=30)

    assert sorted(outcomes) == ["added", "refused"]
    assert limits.youtube_channels(guest) == 1


def test_a_lowered_limit_keeps_everything_and_only_stops_more(tmp_path, fake, guest):
    first = channel_of(guest, LORE, "first")
    channel_of(guest, RAID, "second")
    limit(guest, channels=1)

    records.update(guest, first, "renamed", None, None)
    assert len(records.list_channels(guest)) == 2
    with pytest.raises(limits.Reached, match="limit of 1 YouTube channel\\."):
        records.create(guest, "c", None, found(EXTRA), None, None)
    # A channel without YouTube takes no place.
    records.create(guest, "photos", None, None, None, "@photos")
    worker.Worker(database.APP_URL, "test-key").tick()
    assert one(guest, "SELECT count(*) FROM videos") == 2  # both are still updated


def test_bringing_a_channel_back_needs_a_place(guest):
    first = channel_of(guest, LORE, "first")
    records.update(guest, first, None, None, True)
    channel_of(guest, RAID, "second")
    limit(guest, channels=1)
    empty = guest.execute("INSERT INTO channels (name) VALUES ('empty') RETURNING id").fetchone()[0]
    archived = one(guest, "SELECT id FROM accounts WHERE channel_id = %s", first)

    with pytest.raises(limits.Reached):
        records.update(guest, first, None, None, False)
    with pytest.raises(limits.Reached):  # moving it out of the archive is bringing it back
        records.update_account(guest, archived, empty, None)
    with pytest.raises(limits.Reached):
        records.add_youtube(guest, empty, found(EXTRA))

    assert limits.youtube_channels(guest) == 1
    assert one(guest, "SELECT archived_at IS NOT NULL FROM channels WHERE id = %s", first)


def test_restoring_an_account_needs_a_place(guest):
    channel_of(guest, LORE, "first")
    archived = one(guest, "SELECT id FROM accounts")
    records.update_account(guest, archived, None, True)
    channel_of(guest, RAID, "second")
    limit(guest, channels=1)

    with pytest.raises(limits.Reached):
        records.update_account(guest, archived, None, False)


def test_a_google_sign_in_adds_no_channel_over_the_limit(guest, monkeypatch, tmp_path):
    channel_of(guest, LORE, "first")
    limit(guest, channels=1)
    revoked = []
    monkeypatch.setattr(google, "revoke", revoked.append)
    monkeypatch.setattr(
        google,
        "exchange_code",
        lambda *_: google.Tokens(
            access_token="access", refresh_token="refresh", expires_in=3600, scope="s"
        ),
    )
    monkeypatch.setattr(google, "has_required_scopes", lambda _: True)
    monkeypatch.setattr(google, "own_channel", lambda _: {"id": RAID, "snippet": {"title": "R"}})
    settings = Settings(
        google_client_id="id",
        google_client_secret="secret",
        secret_key="0" * 43 + "=",
        data_dir=tmp_path,
    )
    address = studio.begin_connect_new(guest, settings)
    state_word = address.split("state=")[1].split("&")[0]

    with pytest.raises(studio.StudioError) as refused:
        studio.finish_connect(guest, settings, state_word, "a-code")

    assert refused.value.code == "limit"
    assert revoked == ["refresh"]
    assert one(guest, "SELECT count(*) FROM channels") == 1
    assert one(guest, "SELECT count(*) FROM google_connections") == 0


# --- Through the API --------------------------------------------------------------------------


@pytest.fixture
def people(tmp_path, monkeypatch, fake):
    """The owner and a guest, both signed in."""
    signing_in = FakeGoogle(monkeypatch)
    settings = Settings(
        database_url=database.URL,
        data_dir=tmp_path,
        accounts=True,
        owner_email="owner@example.com",
        sign_in_client_id="client-id",
        sign_in_client_secret="client-secret",
        youtube_api_key="test-key",
    )
    server = browser(settings)
    with server:
        pass  # creates the schema and the app's login
    signed_in = enter(server, signing_in, OWNER_PERSON)
    assert signed_in == "/#/"
    visitor = browser(settings)
    joined = enter(visitor, signing_in, GUEST_PERSON, invite(server))
    assert joined == "/#/"
    (person,) = server.get("/api/people").json()["people"]
    return server, visitor, person["id"], settings


def link(platform_id: str) -> dict:
    return {"youtube_url": f"https://www.youtube.com/channel/{platform_id}"}


@pytest.fixture
def lookup(monkeypatch):
    """Looking a channel up by its link."""
    monkeypatch.setattr(youtube, "fetch_channel", lambda ref, key: found(ref.value))


def test_the_owner_sets_the_default_and_one_persons_limits(people, lookup):
    server, visitor, person, _ = people
    listed = server.get("/api/people").json()
    assert listed["defaults"] == {"channels": 5, "units": 500}
    assert (listed["people"][0]["channels"], listed["people"][0]["units"]) == (None, None)

    changed = server.put("/api/limits", json={"channels": 1, "units": 200})
    assert changed.json() == {"channels": 1, "units": 200}
    added = visitor.post("/api/channels", json=link(LORE))
    assert added.status_code == 201, added.text
    refused = visitor.post("/api/channels", json=link(RAID))
    assert refused.status_code == 409
    assert refused.json()["detail"]["message"] == "You've reached your limit of 1 YouTube channel."
    connect = visitor.post("/api/google/connect")
    assert connect.status_code == 409

    own = server.put(f"/api/people/{person}/limits", json={"channels": 2, "units": None})
    assert own.status_code == 200
    added = visitor.post("/api/channels", json=link(RAID))
    assert added.status_code == 201, added.text
    # The owner is not held by what guests get.
    for platform_id in (LORE, RAID, EXTRA):
        mine = server.post("/api/channels", json=link(platform_id))
        assert mine.status_code == 201, mine.text


@pytest.mark.parametrize(
    "body", [{"channels": -1, "units": 1}, {"channels": 1, "units": 9001}, {"channels": 1}]
)
def test_limits_out_of_range_are_refused(people, body):
    server = people[0]
    refused = server.put("/api/limits", json=body)
    assert refused.status_code == 422


def test_a_guest_neither_reads_nor_changes_limits(people):
    server, visitor, person, _ = people
    for answer in (
        visitor.get("/api/people"),
        visitor.put("/api/limits", json={"channels": 99, "units": 9000}),
        visitor.put(f"/api/people/{person}/limits", json={"channels": 99}),
        visitor.get("/api/updates"),
    ):
        assert answer.status_code == 403
    assert server.get("/api/people").json()["defaults"] == {"channels": 5, "units": 500}


def test_a_lookup_at_the_day_limit_is_refused_with_the_time(people, lookup):
    server, visitor, person, _ = people
    server.put(f"/api/people/{person}/limits", json={"units": 1})
    added = visitor.post("/api/channels", json=link(LORE))
    assert added.status_code == 201

    refused = visitor.post("/api/channels", json=link(RAID))

    assert refused.status_code == 429
    assert refused.json()["detail"] == {
        "field": None,
        "message": limits.OUT_OF_REQUESTS,
        "until": limits.iso(limits.next_reset()),
    }


def test_refresh_works_again_later_even_after_a_restart(people, lookup):
    server, visitor, _, settings = people
    first = visitor.post("/api/videos/refresh")
    assert first.status_code == 200, first.text
    again = first.json()["auto_refresh"]["refresh_again_at"]
    assert again is not None

    visitor.post("/api/channels", json=link(LORE))  # a new channel changes nothing
    restarted = browser(settings)
    restarted.cookies = visitor.cookies
    refused = restarted.post("/api/videos/refresh")

    assert refused.status_code == 429
    assert refused.json()["detail"]["until"] == again
    owner_first = server.post("/api/videos/refresh")
    owner_second = server.post("/api/videos/refresh")
    assert (owner_first.status_code, owner_second.status_code) == (200, 200)


def test_a_guest_is_told_nothing_of_the_quota(people):
    server, visitor, person, _ = people
    server.put(f"/api/people/{person}/limits", json={"units": 0})

    body = visitor.get("/api/videos").json()

    assert body["quota"] is None
    assert body["auto_refresh"]["paused_until"] == limits.iso(limits.next_reset())
    assert body["auto_refresh"]["refresh_again_at"] == body["auto_refresh"]["paused_until"]
    assert server.get("/api/videos").json()["quota"]["limit"] == limits.DAILY_QUOTA


def test_the_status_page_shows_todays_units(people, lookup):
    server, visitor, _, _ = people
    visitor.post("/api/channels", json=link(LORE))
    server.post("/api/channels", json=link(LORE))

    usage = server.get("/api/updates").json()["usage"]

    assert (usage["used"], usage["budget"]) == (2, limits.REFRESH_BUDGET)
    assert usage["resets_at"] == limits.iso(limits.next_reset())
    assert [(row["who"], row["used"], row["limit"]) for row in usage["people"]] == [
        ("You", 1, None),
        ("Sam", 1, 500),
    ]


def test_a_call_two_people_need_counts_for_each(owner, guest):
    spend(owner, 3)
    spend(guest, 3)
    server_spent(owner, 3)
    system = database.db.open_db(database.APP_URL, database.db.SYSTEM)
    with system as conn:
        usage = state.usage(conn)
    assert sum(row["used"] for row in usage["people"]) > usage["used"]


def test_without_accounts_nothing_changes(tmp_path, fake):
    add_channel(tmp_path, "Lore", LORE)
    with make_client(tmp_path) as client:
        first = client.post("/api/videos/refresh")
        second = client.post("/api/videos/refresh")
        body = client.get("/api/videos").json()

        assert (first.status_code, second.status_code) == (200, 200)
        assert body["auto_refresh"]["paused_until"] is None
        assert body["auto_refresh"]["refresh_again_at"] is None
        assert body["quota"]["used"] > 0
        assert client.get("/api/updates").json()["usage"] is None
        assert client.put("/api/limits", json={"channels": 1, "units": 1}).status_code == 404


def test_postgresql_refuses_defaults_set_by_a_guest(guest):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        limits.set_defaults(guest, 99, 9000)


def test_the_owners_defaults_hold_the_guests(owner, guest):
    limits.set_defaults(owner, 2, 30)
    assert limits.of_user(guest) == {"channels": 2, "units": 30}


def test_one_last_unit_is_a_pause_and_not_an_empty_refresh(tmp_path, fake, guest):
    channel_of(guest, LORE)
    limit(guest, units=1)  # the call for the channel takes it

    result = videos.refresh_youtube_videos(guest, "test-key")

    assert result.paused and not result.errors


def test_switching_youtube_off_and_on_does_not_skip_the_wait(fake, owner, guest):
    def run_again(conn) -> int:
        conn.execute(
            "INSERT INTO job_runs (job, started_at) VALUES ('videos', now()) "
            "ON CONFLICT (user_id, job) DO UPDATE SET started_at = now()"
        )
        switch.set_network(conn, "youtube", False)
        switch.set_network(conn, "youtube", True)
        return one(conn, "SELECT count(*) FROM job_runs WHERE job = 'videos'")

    assert run_again(guest) == 1
    assert run_again(owner) == 0
