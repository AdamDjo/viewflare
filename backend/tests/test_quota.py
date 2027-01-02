"""Spending less of the YouTube quota: what is read when, what users share, and what the
figures say of videos on either side of the hourly limit."""

from datetime import UTC, datetime, timedelta

import database
import pytest
from test_comments import FakeComments, thread
from test_videos import LORE, RAID, FakeYouTube, add_channel, make_client, video_item

from viewflare.analytics import overview, studio
from viewflare.content import history, videos, youtube_reader
from viewflare.content.history import DAY, HOUR
from viewflare.inbox import comments
from viewflare.jobs import worker
from viewflare.platforms import youtube

NOW = int(datetime.now(UTC).timestamp())
GUEST = 2


def iso(seconds: int) -> str:
    return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class Counting(FakeYouTube):
    """The fake API, remembering which videos each call asked for."""

    def __init__(self, uploads):
        super().__init__(uploads)
        self.asked: list[list[str]] = []
        self.broken: str | None = None  # a videos call holding this ID fails

    def __call__(self, url, api_key):
        if "/videos?" in url:
            ids = url.split("id=")[1].split("&")[0].split("%2C")
            self.asked.append(ids)
            if self.broken in ids:
                self.calls.append("videos")
                raise youtube.YouTubeError("YouTube API error 500: Backend Error", 500)
        return super().__call__(url, api_key)


def released(age: int, name: str, **stats: str) -> dict:
    return video_item(name, iso(NOW - age), **{"viewCount": "100", **stats})


@pytest.fixture
def fake(monkeypatch):
    api = Counting({LORE: [released(2 * DAY, "new"), released(40 * DAY, "old")], RAID: []})
    monkeypatch.setattr(youtube, "get_json", api)
    return api


@pytest.fixture
def conn():
    connection = database.connect()
    yield connection
    connection.close()


def refresh(conn, **options):
    return videos.refresh_youtube_videos(conn, "test-key", **options)


def stored(conn) -> dict[str, dict]:
    return {
        row["platform_id"]: dict(row)
        for row in conn.execute("SELECT * FROM videos ORDER BY platform_id")
    }


# --- What is read when -------------------------------------------------------------------------


def test_an_older_video_is_read_once_a_day(tmp_path, fake, conn):
    add_channel(tmp_path, "Lore", LORE)
    fake.uploads[LORE] = [released(40 * DAY, "old")]
    refresh(conn)
    database.let_time_pass("1 hour")
    refresh(conn)

    assert fake.asked == [["old"]]  # nothing else to ask: no call for it alone

    database.let_time_pass("22 hours")
    refresh(conn)
    assert fake.asked == [["old"], ["old"]]


def test_an_older_video_takes_the_free_room_of_a_call(tmp_path, fake, conn):
    add_channel(tmp_path, "Lore", LORE)
    refresh(conn)
    database.let_time_pass("1 hour")
    fake.uploads[LORE][1]["statistics"]["viewCount"] = "5000"

    refresh(conn)

    assert fake.asked[-1] == ["new", "old"]  # one call either way
    assert stored(conn)["old"]["views"] == 5000


def test_only_the_first_page_of_uploads_is_read_between_two_full_readings(tmp_path, fake, conn):
    add_channel(tmp_path, "Lore", LORE)
    fake.page_size = 1
    refresh(conn)
    assert fake.calls.count("playlistItems") == 2
    database.let_time_pass("1 hour")
    fake.uploads[LORE].insert(0, released(HOUR, "newest"))

    refresh(conn)

    # The new video's page, then one with a video already known.
    assert fake.calls.count("playlistItems") == 4
    assert set(stored(conn)) == {"new", "newest", "old"}
    database.let_time_pass("23 hours")
    refresh(conn)
    assert fake.calls.count("playlistItems") == 7


def test_a_removed_video_is_noticed_when_it_is_read(tmp_path, fake, conn):
    add_channel(tmp_path, "Lore", LORE)
    refresh(conn)
    database.let_time_pass("1 hour")
    fake.missing = {"new"}

    refresh(conn)

    assert stored(conn)["new"]["removed_at"] is not None
    assert stored(conn)["old"]["removed_at"] is None


def test_the_refresh_button_reuses_what_was_just_read(tmp_path, fake):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        client.post("/api/videos/refresh")
        client.post("/api/videos/refresh")
        assert fake.calls == ["channels", "playlistItems", "videos"]

        add_channel(tmp_path, "Raid", RAID)  # the first look at a new channel reads only it
        client.post("/api/videos/refresh")
        assert fake.calls.count("videos") == 1 and fake.calls.count("channels") == 2

        database.let_time_pass("6 minutes")
        client.post("/api/videos/refresh")

    assert fake.asked == [["new", "old"], ["new", "old"]]  # the button reads older ones too


# --- Failures ----------------------------------------------------------------------------------


def test_one_failing_call_loses_only_its_videos(tmp_path, fake, conn):
    add_channel(tmp_path, "Lore", LORE)
    fake.uploads[LORE] = [released(HOUR * n, f"v{n:02}") for n in range(1, 61)]
    fake.broken = "v55"

    result = refresh(conn)

    assert len(stored(conn)) == 50
    assert result.errors == ["YouTube API error 500: Backend Error"]
    assert videos.quota_used(conn) == 5  # channels, two pages, two videos calls: all counted
    listed = conn.execute("SELECT videos_listed_at, videos_error FROM accounts").fetchone()
    assert listed["videos_listed_at"] is None  # so the missed ones are listed again
    fake.broken = None
    refresh(conn)
    assert len(stored(conn)) == 60


# --- Both sides of the hourly limit ------------------------------------------------------------


@pytest.mark.parametrize(("age", "views_24h"), [(history.HOURLY_AGE - DAY, None), (40 * DAY, 60)])
def test_figures_of_today_after_a_day_between_two_readings(tmp_path, fake, conn, age, views_24h):
    add_channel(tmp_path, "Lore", LORE)
    fake.uploads[LORE] = [released(age, "one", viewCount="40")]
    refresh(conn)
    database.let_time_pass("20 hours")
    conn.execute("UPDATE video_snapshots SET taken_at = taken_at - %s", (25 * HOUR,))
    fake.uploads[LORE][0]["statistics"]["viewCount"] = "100"

    refresh(conn, max_age=timedelta(0))

    assert stored(conn)["one"]["views_24h"] == (58 if views_24h else None)


@pytest.mark.parametrize(
    ("age", "shown"), [(history.HOURLY_AGE - DAY, False), (history.HOURLY_AGE + DAY, True)]
)
def test_an_older_video_stays_fresh_until_its_next_reading(tmp_path, fake, age, shown):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        fake.uploads[LORE] = [released(age, "one")]
        client.post("/api/videos/refresh")
        conn = database.connect()
        conn.execute(
            "UPDATE videos SET views_24h = 500, synced_at = synced_at - interval '20 hours'"
        )
        video = client.get("/api/videos").json()["videos"][0]
        loaded = overview._load_videos(conn, NOW)[0]
        conn.close()

    assert (video["views_24h"] == 500) is shown
    assert (loaded.views_24h == 500) is shown


def test_a_video_read_daily_gains_up_to_its_last_reading():
    video = overview.Video(
        id=1, channel_id=1, account_id=1, platform_id="v", title="v", thumbnail_url=None,
        published=NOW - 40 * DAY, duration=600, views=300, views_24h=None, rising=False,
        score=None, synced=NOW - 20 * HOUR, lag=20 * HOUR,
        points=[(NOW - 44 * HOUR, 200), (NOW - 20 * HOUR, 300)],
    )  # fmt: skip

    assert overview.gain(video, NOW - DAY, NOW) == (100, True)


def test_two_windows_of_a_video_read_daily_never_count_the_same_hours():
    video = overview.Video(
        id=1, channel_id=1, account_id=1, platform_id="v", title="v", thumbnail_url=None,
        published=NOW - 40 * DAY, duration=600, views=300, views_24h=None, rising=False,
        score=None, synced=NOW - 20 * HOUR, lag=20 * HOUR,
        points=[(NOW - 68 * HOUR, 100), (NOW - 44 * HOUR, 200), (NOW - 20 * HOUR, 300)],
    )  # fmt: skip

    assert overview.gain(video, NOW - DAY, NOW) == (100, True)
    assert overview.gain(video, NOW - 2 * DAY, NOW - DAY) == (100, True)


def test_a_video_leaving_the_hourly_age_stays_fresh_until_its_next_reading():
    published = NOW - history.HOURLY_AGE

    read = published + history.HOURLY_AGE - HOUR
    assert history.stale_after(published, read) == history.DAILY_STALE_AFTER


# --- Comments ----------------------------------------------------------------------------------


@pytest.fixture
def talk(monkeypatch):
    api = FakeComments(
        {LORE: [released(DAY, "v1", commentCount="1")]},
        {"v1": [thread("q1", "How?")]},
    )
    monkeypatch.setattr(youtube, "get_json", api)
    return api


def comment_reads(tmp_path, talk, conn) -> int:
    before = len(talk.comment_calls)
    database.let_time_pass("1 hour")
    refresh(conn)
    comments.sync_all(conn, "test-key")
    return len(talk.comment_calls) - before


def waiting(conn) -> list[str]:
    return [row[0] for row in conn.execute("SELECT comment_id FROM comments_to_answer")]


def test_comments_are_read_again_when_their_count_changes_or_a_day_passed(tmp_path, talk, conn):
    add_channel(tmp_path, "Lore", LORE)
    assert comment_reads(tmp_path, talk, conn) == 1
    assert comment_reads(tmp_path, talk, conn) == 0

    talk.uploads[LORE][0]["statistics"]["commentCount"] = "2"  # the owner answered
    talk.threads["v1"] = [thread("q1", "How?", replies=[LORE])]
    assert comment_reads(tmp_path, talk, conn) == 1
    assert waiting(conn) == []

    talk.threads["v1"] = [thread("q2", "Why?")]  # one deleted, one added: the same count
    assert comment_reads(tmp_path, talk, conn) == 0
    database.let_time_pass("22 hours")
    assert comment_reads(tmp_path, talk, conn) == 1
    assert waiting(conn) == ["q2"]


def test_comments_turned_off_then_on_again_are_read_again(tmp_path, talk, conn):
    add_channel(tmp_path, "Lore", LORE)
    comment_reads(tmp_path, talk, conn)
    del talk.uploads[LORE][0]["statistics"]["commentCount"]
    assert comment_reads(tmp_path, talk, conn) == 0

    talk.uploads[LORE][0]["statistics"]["commentCount"] = "2"

    assert comment_reads(tmp_path, talk, conn) == 1


def test_comments_that_failed_are_asked_again(tmp_path, talk, conn):
    add_channel(tmp_path, "Lore", LORE)
    talk.threads["v1"] = youtube.YouTubeError("YouTube API error 500: Backend Error", 500)
    assert comment_reads(tmp_path, talk, conn) == 1

    talk.threads["v1"] = [thread("q1", "How?")]

    assert comment_reads(tmp_path, talk, conn) == 1
    assert waiting(conn) == ["q1"]


def test_comments_are_read_again_after_a_disconnect(tmp_path, talk, conn):
    add_channel(tmp_path, "Lore", LORE)
    comment_reads(tmp_path, talk, conn)
    with conn.transaction():
        studio._erase_figures(conn, 1)
    assert comment_reads(tmp_path, talk, conn) == 0

    conn.execute("UPDATE accounts SET comments_stopped = false")  # connected again

    assert comment_reads(tmp_path, talk, conn) == 1
    assert waiting(conn) == ["q1"]


# --- Several users -----------------------------------------------------------------------------


def add_guest_following(tmp_path, platform_id: str) -> None:
    with database.db.open_db(database.URL, database.db.SYSTEM) as owner:
        owner.execute(
            "INSERT INTO users (email, hashed_password, is_verified) "
            "VALUES ('guest@example.com', '!', true)"
        )
    guest = database.connect(GUEST)
    channel = guest.execute("INSERT INTO channels (name) VALUES ('g') RETURNING id").fetchone()[0]
    guest.execute(
        "INSERT INTO accounts (channel_id, platform, platform_id) VALUES (%s, 'youtube', %s)",
        (channel, platform_id),
    )
    guest.close()


def counted(user: int) -> int:
    conn = database.connect(user)
    row = conn.execute("SELECT sum(units) FROM user_api_usage").fetchone()
    conn.close()
    return row[0]


def test_a_video_two_users_follow_is_read_once(tmp_path, fake, conn):
    add_channel(tmp_path, "Lore", LORE)
    add_guest_following(tmp_path, LORE)

    worker.Worker(database.APP_URL, "test-key").tick()

    assert fake.calls == ["channels", "playlistItems", "videos"]
    assert videos.quota_used(conn) == 3
    # Each is counted what they would have cost alone, whatever the other one follows.
    assert (counted(database.OWNER), counted(GUEST)) == (3, 3)
    for user in (database.OWNER, GUEST):
        own = database.connect(user)
        assert set(stored(own)) == {"new", "old"}
        own.close()


def test_a_refresh_nearly_due_joins_the_one_that_is_due(tmp_path, fake, conn):
    add_channel(tmp_path, "Lore", LORE)
    add_guest_following(tmp_path, LORE)
    worker.Worker(database.APP_URL, "test-key").tick()
    fake.calls.clear()
    for user, ago in ((database.OWNER, "61 minutes"), (GUEST, "40 minutes")):
        own = database.connect(user)
        own.execute("UPDATE job_runs SET started_at = now() - %s::interval", (ago,))
        own.close()

    worker.Worker(database.APP_URL, "test-key").tick()

    assert fake.calls == ["channels", "playlistItems", "videos"]
    for user in (database.OWNER, GUEST):
        own = database.connect(user)
        started = own.execute("SELECT started_at FROM job_runs").fetchone()[0]
        assert NOW - history.epoch(started) < 60
        own.close()


def test_nothing_read_for_another_user_reaches_one_without_room_of_their_own(tmp_path, fake, conn):
    """The guest's refresh reads the video for its comments; the owner, whose own refresh would
    make no videos call, must not get fresher figures out of that."""
    add_channel(tmp_path, "Lore", LORE)
    fake.uploads[LORE] = [released(40 * DAY, "old")]
    refresh(conn)
    database.let_time_pass("1 hour")
    before = stored(conn)["old"]["synced_at"]
    reader = videos.reader(conn, "test-key")
    reader.videos(["old"])

    refresh(conn, shared=reader)

    assert stored(conn)["old"]["synced_at"] == before


def test_the_refresh_button_reads_old_videos_left_behind_by_a_recent_run(tmp_path, fake, conn):
    add_channel(tmp_path, "Lore", LORE)
    refresh(conn)
    conn.execute(
        "UPDATE videos SET synced_at = now() - interval '20 hours' WHERE platform_id = 'old'"
    )
    fake.asked.clear()

    refresh(conn, max_age=timedelta(minutes=5))

    assert fake.asked == [["old", "new"]]  # "new" comes free, in the room left


def test_comments_are_never_older_than_the_count_read_with_them(tmp_path, talk, conn, monkeypatch):
    reader = videos.reader(conn, "test-key")
    reader.comment_threads("v1")
    monkeypatch.setattr(youtube_reader.time, "monotonic", lambda: 10**9)
    reader.videos(["v1"])

    reader.comment_threads("v1")

    assert len(talk.comment_calls) == 2
