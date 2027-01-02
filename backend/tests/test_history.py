"""History of video stats: snapshots, the figures computed from them, and the hourly refresh."""

import contextlib
import threading
import time
from datetime import UTC, datetime, timedelta

import database as test_database
import pytest
from fastapi.testclient import TestClient
from test_videos import LORE, RAID, FakeYouTube, add_channel, ids, make_client, video_item

from viewflare.app import create_app
from viewflare.content import history, videos
from viewflare.content.history import DAY, HOUR
from viewflare.core.config import Settings
from viewflare.core.db import init_db, update_lock
from viewflare.jobs import scheduler, worker
from viewflare.platforms import youtube

NOW = int(datetime.now(UTC).timestamp())


def iso(seconds: int) -> str:
    return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def fake_youtube(monkeypatch):
    released = iso(NOW - 30 * DAY)
    fake = FakeYouTube(
        {
            LORE: [
                video_item("one", released, viewCount="1000", likeCount="10"),
                video_item("two", released, viewCount="200"),
            ],
            RAID: [video_item("raid", released, viewCount="50")],
        }
    )
    monkeypatch.setattr(youtube, "get_json", fake)
    return fake


@pytest.fixture
def conn(tmp_path):
    init_db(test_database.URL)
    connection = test_database.connect()
    with connection.transaction():
        connection.execute("INSERT INTO accounts (platform, platform_id) VALUES ('youtube', 'UC1')")
    yield connection
    connection.close()


def add_video(
    conn, name: str, age: int, snapshots: dict[int, int | None], duration: int = 600
) -> int:
    """A video released `age` seconds ago, with views at `{seconds before NOW: views}`."""
    with conn.transaction():
        video_id = conn.execute(
            "INSERT INTO videos (account_id, platform_id, title, published_at, "
            "duration_seconds, synced_at) VALUES (1, %s, %s, %s, %s, %s) RETURNING id",
            (name, name, iso(NOW - age), duration, iso(NOW)),
        ).fetchone()[0]
        conn.executemany(
            "INSERT INTO video_snapshots (video_id, taken_at, views) VALUES (%s, %s, %s)",
            [(video_id, NOW - ago, views) for ago, views in snapshots.items()],
        )
    return video_id


def metrics(conn, video_id: int):
    history.update_metrics(conn, 1, NOW)
    return conn.execute("SELECT * FROM videos WHERE id = %s", (video_id,)).fetchone()


def snapshots(conn, platform_id: str) -> list[int]:
    return [
        row[0]
        for row in conn.execute(
            "SELECT video_snapshots.views FROM video_snapshots JOIN videos ON videos.id = video_id "
            "WHERE platform_id = %s ORDER BY taken_at",
            (platform_id,),
        )
    ]


def age_history(seconds: int) -> None:
    """Pretend every stored snapshot was taken `seconds` earlier."""
    connection = test_database.connect()
    with connection.transaction():
        connection.execute("UPDATE video_snapshots SET taken_at = taken_at - %s", (seconds,))
    connection.close()
    test_database.let_time_pass(f"{seconds} seconds")


def refresh_a_day_ago(client) -> None:
    """Two refreshes, 24 and 22 hours ago: they surround "24 hours before" the next one,
    whatever second it happens in."""
    client.post("/api/videos/refresh")
    age_history(2 * HOUR)
    client.post("/api/videos/refresh")
    age_history(22 * HOUR)


def test_every_refresh_adds_a_snapshot(tmp_path, fake_youtube):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        refresh_a_day_ago(client)
        fake_youtube.uploads[LORE][0]["statistics"]["viewCount"] = "1120"
        body = client.post("/api/videos/refresh").json()

    connection = test_database.connect()
    assert snapshots(connection, "one") == [1000, 1000, 1120]
    likes = connection.execute("SELECT count(likes) FROM video_snapshots").fetchone()[0]
    connection.close()
    assert likes == 3
    one = next(v for v in body["videos"] if v["platform_id"] == "one")
    assert one["views_24h"] == 120
    assert one["rising"] is True  # 120 in a day against about 34 a day before


def test_first_refresh_has_nothing_to_compare_yet(tmp_path, fake_youtube):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        body = client.post("/api/videos/refresh").json()

    for video in body["videos"]:
        assert (video["views_24h"], video["rising"], video["score"]) == (None, False, None)


def test_sort_by_the_last_24_hours_puts_unknown_last(tmp_path, fake_youtube):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        refresh_a_day_ago(client)
        fake_youtube.uploads[LORE][1]["statistics"]["viewCount"] = "900"
        add_channel(tmp_path, "Raid", RAID)
        client.post("/api/videos/refresh")
        down = client.get("/api/videos?sort=views_24h").json()
        up = client.get("/api/videos?sort=views_24h&order=asc").json()

    assert ids(down) == ["two", "one", "raid"]
    assert ids(up) == ["one", "two", "raid"]


def test_figures_about_now_are_hidden_when_the_last_refresh_is_old(tmp_path, fake_youtube):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        client.post("/api/videos/refresh")
        connection = test_database.connect()
        with connection.transaction():
            connection.execute(
                "UPDATE videos SET views_24h = 500, rising = true, synced_at = %s",
                (iso(NOW - history.DAILY_STALE_AFTER - HOUR),),
            )
        connection.close()
        body = client.get("/api/videos").json()

    assert [(v["views_24h"], v["rising"]) for v in body["videos"]] == [(None, False)] * 2


def test_a_removed_video_keeps_its_history_if_it_comes_back(tmp_path, fake_youtube):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        client.post("/api/videos/refresh")
        age_history(HOUR)
        fake_youtube.missing = {"two"}
        gone = client.post("/api/videos/refresh").json()
        fake_youtube.missing = set()
        age_history(HOUR)
        back = client.post("/api/videos/refresh").json()

    assert ids(gone) == ["one"]
    assert gone["total"] == gone["channels"][0]["accounts"][0]["video_count"] == 1
    assert sorted(ids(back)) == ["one", "two"]
    connection = test_database.connect()
    assert snapshots(connection, "two") == [200, 200]
    connection.close()


def test_a_video_gone_for_a_month_is_deleted_with_its_history(tmp_path, fake_youtube):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        client.post("/api/videos/refresh")
        test_database.let_time_pass()
        fake_youtube.missing = {"two"}
        client.post("/api/videos/refresh")
        connection = test_database.connect()
        with connection.transaction():
            connection.execute(
                "UPDATE videos SET removed_at = %s WHERE removed_at IS NOT NULL",
                (iso(NOW - (videos.REMOVED_KEPT_DAYS + 1) * DAY),),
            )
        test_database.let_time_pass()
        client.post("/api/videos/refresh")

    assert snapshots(connection, "two") == []
    assert connection.execute("SELECT count(*) FROM videos").fetchone()[0] == 1
    orphans = connection.execute(
        "SELECT count(*) FROM video_snapshots WHERE video_id NOT IN (SELECT id FROM videos)"
    ).fetchone()[0]
    assert orphans == 0
    connection.close()


def test_moving_an_account_keeps_its_history(tmp_path, fake_youtube):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        other = add_channel(tmp_path, "Other", None)
        client.post("/api/videos/refresh")
        age_history(HOUR)
        client.patch("/api/accounts/1", json={"channel_id": other})
        client.post("/api/videos/refresh")

    connection = test_database.connect()
    assert snapshots(connection, "one") == [1000, 1000]
    connection.close()


def test_old_snapshots_are_thinned_to_one_a_day(conn):
    midnight = NOW - NOW % DAY
    day = midnight - 20 * DAY
    kept_recent = {NOW - (midnight - DAY + h * HOUR): h for h in (1, 2)}
    old = {NOW - (day + h * HOUR): 100 + h for h in (1, 5, 9)}
    video = add_video(conn, "old", 400 * DAY, old | kept_recent)
    # Released that same day: its first week is kept hour by hour.
    young = add_video(conn, "young", NOW - day, old)

    with conn.transaction():
        history.thin_snapshots(conn, 1, NOW)

    assert snapshots(conn, "old") == [109, 1, 2]
    assert snapshots(conn, "young") == [101, 105, 109]
    assert video != young


@pytest.mark.parametrize(
    ("points", "expected"),
    [
        ([], None),
        ([(0, 100)], None),  # nothing older than a day yet
        ([(-3 * HOUR, 90), (0, 100)], None),
        ([(-DAY, 40), (0, 100)], 60),
        ([(-26 * HOUR, 40), (-22 * HOUR, 80), (0, 100)], 40),  # read between two snapshots
        ([(-48 * HOUR, 40), (0, 100)], None),  # too far apart to guess
    ],
)
def test_views_gained(points, expected):
    published = NOW - 100 * DAY
    shifted = [(NOW + offset, views) for offset, views in points]
    assert history.views_gained(published, shifted) == expected


def test_a_video_released_today_gained_all_its_views_today():
    assert history.views_gained(NOW - 5 * HOUR, [(NOW, 70)]) == 70


@pytest.mark.parametrize(
    ("age", "views", "gained", "rising"),
    [
        (11 * DAY, 1200, 200, True),  # twice its usual 100 a day
        (11 * DAY, 1150, 150, False),
        (11 * DAY, 24, 24, False),  # too few views to matter
        (DAY, 500, 500, False),  # no usual day to compare with yet
        (11 * DAY, 1200, None, False),
    ],
)
def test_rising(age, views, gained, rising):
    assert history.is_rising(age, views, gained) is rising


def test_score_compares_with_similar_videos_at_the_same_age(conn):
    age = 10 * HOUR
    new = add_video(conn, "new", age, {0: 230})
    # Five older videos had these views when they were 10 hours old.
    for index, views in enumerate((80, 90, 100, 200, 400)):
        older = (index + 5) * DAY
        add_video(conn, f"older{index}", older, {older - age: views, 0: 9000})
    add_video(conn, "short", 5 * DAY, {5 * DAY - age: 1}, duration=30)  # another kind
    add_video(conn, "unseen", 50 * DAY, {0: 7})  # not tracked when it was that young

    row = metrics(conn, new)

    assert (row["score"], row["score_peers"]) == (2.3, 5)


def test_score_needs_five_comparable_videos(conn):
    new = add_video(conn, "new", 10 * HOUR, {0: 230})
    for index in range(4):
        add_video(conn, f"older{index}", 5 * DAY, {5 * DAY - 10 * HOUR: 100})

    row = metrics(conn, new)

    assert (row["score"], row["score_peers"]) == (None, 4)


def test_a_hidden_count_has_no_figures(conn):
    video = add_video(conn, "hidden", 10 * DAY, {DAY: 100, 0: None})

    row = metrics(conn, video)

    assert (row["views_24h"], row["rising"], row["score"]) == (None, 0, None)


@pytest.fixture
def database(tmp_path, fake_youtube):
    init_db(test_database.URL)
    add_channel(tmp_path, "Lore", LORE)
    connection = test_database.connect()
    yield connection
    connection.close()


def test_an_automatic_run_records_its_result(database):
    assert scheduler.run_once(database, "test-key") is True

    run = scheduler.last_run(database)
    assert (run["ok"], run["message"]) == (True, "Refreshed 1 YouTube account.")
    assert run["finished_at"] >= run["started_at"]


def test_an_automatic_run_says_what_failed(database, fake_youtube):
    fake_youtube.failing = {LORE}

    scheduler.run_once(database, "test-key")

    run = scheduler.last_run(database)
    assert run["ok"] is False
    assert run["message"] == "1 of 1 accounts failed: YouTube API error 500: Backend Error"


def test_an_unexpected_error_is_recorded_without_its_details(database, monkeypatch):
    def broken(*args, **options):
        raise OSError("C:/secret/path")

    monkeypatch.setattr(videos, "refresh_youtube_videos", broken)

    scheduler.run_once(database, "test-key")

    run = scheduler.last_run(database)
    assert run["ok"] is False
    assert "OSError" in run["message"] and "secret" not in run["message"]


def test_an_automatic_run_waits_while_a_manual_refresh_runs(database):
    scheduler.run_once(database, "test-key")
    before = scheduler.last_run(database)
    with contextlib.closing(test_database.connect()) as other, update_lock(other) as taken:
        assert taken
        assert scheduler.run_once(database, "test-key") is False

    assert scheduler.last_run(database) == before


def test_the_schedule_is_hourly_and_survives_a_restart(tmp_path, database, fake_youtube):
    refresher = worker.Worker(test_database.APP_URL, "test-key")
    refresher.tick()
    refresher.tick()
    assert fake_youtube.calls.count("channels") == 1

    with database.transaction():
        database.execute("UPDATE job_runs SET started_at = %s", (iso(NOW - HOUR - 60),))
    worker.Worker(test_database.APP_URL, "test-key").tick()
    assert fake_youtube.calls.count("channels") == 2


def test_a_clock_moved_back_does_not_stall_the_schedule(database):
    now = datetime.now(UTC)
    with database.transaction():
        database.execute(
            "INSERT INTO job_runs (job, started_at) VALUES ('videos', %s)",
            (iso(NOW + 30 * DAY),),
        )

    assert scheduler.next_run_at(database, now) == now


def test_automatic_runs_stay_within_the_daily_budget(database, fake_youtube):
    videos.record_usage(database, videos.REFRESH_BUDGET)

    scheduler.run_once(database, "test-key")

    assert fake_youtube.calls == []
    assert "quota is used up" in scheduler.last_run(database)["message"]


def test_a_run_cut_short_is_marked_when_the_app_starts_again(database):
    with database.transaction():
        database.execute(
            "INSERT INTO job_runs (job, started_at) VALUES ('videos', %s)", (iso(NOW - 60),)
        )

    scheduler.mark_interrupted(database)

    run = scheduler.last_run(database)
    assert run["ok"] is False
    assert "stopped before" in run["message"]


def test_the_worker_refreshes_on_its_own_when_enabled(tmp_path, fake_youtube, monkeypatch):
    monkeypatch.setattr(worker, "START_DELAY_SECONDS", 0)
    init_db(test_database.URL)
    add_channel(tmp_path, "Lore", LORE)
    settings = Settings(
        database_url=test_database.URL,
        data_dir=tmp_path,
        youtube_api_key="test-key",
        auto_refresh=True,
    )

    with TestClient(create_app(settings), base_url="http://localhost") as client:
        status = client.get("/api/videos").json()["auto_refresh"]
        assert status["last_run"] is None  # the web app alone runs nothing
        assert status["delay"] == "Automatic updates are not running. See Settings."

        job = worker.Worker(client.app.state.settings.database_url, "test-key", settings)
        running = threading.Thread(target=job.run_forever)
        running.start()
        try:
            deadline = time.monotonic() + 10
            while True:
                status = client.get("/api/videos").json()["auto_refresh"]
                if status["last_run"] and status["last_run"]["finished_at"] and not status["delay"]:
                    break
                assert time.monotonic() < deadline, "no automatic refresh happened"
                time.sleep(0.05)
        finally:
            job.stopping.set()
            running.join(timeout=10)

    assert status["enabled"] is True
    assert status["last_run"]["ok"] is True
    started = datetime.fromisoformat(status["last_run"]["started_at"])
    assert datetime.fromisoformat(status["next_run_at"]) == started + timedelta(hours=1)


@pytest.mark.parametrize(
    ("api_key", "auto", "reason"),
    [("test-key", False, "VIEWFLARE_AUTO_REFRESH"), ("", True, "Settings")],
)
def test_the_page_says_why_automatic_refresh_is_off(tmp_path, fake_youtube, api_key, auto, reason):
    settings = Settings(
        database_url=test_database.URL,
        data_dir=tmp_path,
        youtube_api_key=api_key,
        auto_refresh=auto,
    )

    with TestClient(create_app(settings), base_url="http://localhost") as client:
        status = client.get("/api/videos").json()["auto_refresh"]

    assert (status["enabled"], status["next_run_at"], status["last_run"]) == (False, None, None)
    assert reason in status["off_reason"]
    assert fake_youtube.calls == []


def test_a_huge_library_refreshes_less_often(database, monkeypatch):
    assert scheduler.interval(database) == timedelta(hours=1)
    monkeypatch.setattr(videos, "refresh_cost", lambda conn: (videos.REFRESH_BUDGET // 12, 0))

    assert scheduler.interval(database) == timedelta(hours=2)


def test_refresh_cost_matches_the_quota_spent(database):
    scheduler.run_once(database, "test-key")

    run, _ = videos.refresh_cost(database)
    assert run == videos.quota_used(database) == 3


def test_pages_can_read_while_a_refresh_writes(tmp_path, database):
    reader = test_database.connect()
    with database.transaction():
        database.execute("LOCK TABLE channels IN EXCLUSIVE MODE")
        database.execute("UPDATE channels SET name = 'Busy'")
        assert reader.execute("SELECT name FROM channels").fetchone()[0] == "Lore"
    reader.close()


@pytest.mark.parametrize(
    ("others", "views", "side"),
    [
        # A regular channel: its videos are close to one another.
        ((190, 200, 200, 210, 220), 320, 1),
        ((190, 200, 200, 210, 220), 110, -1),
        ((190, 200, 200, 210, 220), 250, 0),
        # An irregular one: 1.5 times the median is ordinary there.
        ((100, 150, 200, 900, 1500), 400, 0),
        ((100, 150, 200, 900, 1500), 1500, 1),
        # Under 0.6 times the median, yet inside the middle half: ordinary for this channel.
        ((50, 100, 1000, 1100, 1200), 400, 0),
    ],
)
def test_far_above_or_below_is_also_outside_the_usual_range(others, views, side):
    low, usual, high = history.usual_range(list(others))

    assert history.stands_out(views / usual, low / usual, high / usual) == side


def test_the_usual_comes_from_the_latest_videos(conn):
    new = add_video(conn, "new", 10 * HOUR, {0: 1000})
    for index in range(history.SCORE_PEERS):
        add_video(conn, f"late{index}", (index + 2) * DAY, {(index + 2) * DAY - 10 * HOUR: 500})
    for index in range(20):  # old and tiny: left out
        older = (index + 100) * DAY
        add_video(conn, f"old{index}", older, {older - 10 * HOUR: 10})

    row = metrics(conn, new)

    assert (row["score"], row["score_peers"]) == (2.0, history.SCORE_PEERS)
