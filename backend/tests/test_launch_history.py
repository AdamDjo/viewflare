"""The first 24 hours of videos without hourly history, estimated from Google's daily views."""

from datetime import UTC, datetime, timedelta

import database
import pytest
import test_studio
from test_launches import five_peers, launch, new
from test_overview import NOW, make_video

from viewflare.analytics import launch_history, launches, overview
from viewflare.content.history import DAY, HOUR
from viewflare.core import features
from viewflare.core.db import connect
from viewflare.jobs import discord, scheduler
from viewflare.platforms import google

# The Studio tests' fake Google and app, shared as fixtures.
client = test_studio.client
fake_google = test_studio.fake_google

PACIFIC = launch_history.PACIFIC
# What the sync sees as now: 10 December 2026, late morning in California.
TODAY = datetime(2026, 12, 10, 19, 0, tzinfo=UTC)


def at(month: int, day: int, hour: int = 0, minute: int = 0) -> int:
    """A Pacific time, in Unix seconds."""
    return int(datetime(2026, month, day, hour, minute, tzinfo=PACIFIC).timestamp())


# --- The estimate ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("published", "release", "after", "expected"),
    [
        # Released at 09:00: 15 hours of the release day, 9 of the next one.
        (at(11, 10, 9), 100, 240, 100 + 240 * 9 // 24),
        # Just before midnight: nearly all of the next day.
        (at(11, 10, 23, 30), 2, 480, 2 + 480 * 47 // 48),
        # At midnight the release day is the first 24 hours.
        (at(11, 10), 100, None, 100),
        # The autumn day has 25 hours, the spring day 23.
        (at(11, 1), 250, None, 240),
        (at(3, 8), 230, 240, 230 + 240 // 24),
        # The day before the autumn change: the next day lasts 25 hours.
        (at(10, 31, 12), 100, 250, 100 + 250 * 12 // 25),
        (at(11, 10, 9), None, 240, None),
        (at(11, 10, 9), 100, None, None),
    ],
)
def test_the_first_24_hours_from_two_pacific_days(published, release, after, expected):
    assert launch_history.estimate(published, release, after) == expected


# --- The alert ---------------------------------------------------------------------------


def untracked(video_id: int, days_ago: float, **values) -> overview.Video:
    """An earlier video ViewFlare did not see launch."""
    age = int(days_ago * DAY)
    return make_video(age, {0: 5000}, id=video_id, platform_id=f"p{video_id}", **values)


def day_old(views: int, **values) -> overview.Video:
    """The video being judged: 30 hours old, with `views` when it was 24 hours old."""
    return make_video(
        30 * HOUR,
        {29 * HOUR: 1, 6 * HOUR: views, 0: views + 5},
        id=99,
        views=views + 5,
        title="New one",
        **values,
    )


OLD = [untracked(i, 40 + i) for i in range(1, 6)]
ESTIMATES = {video.id: 200 for video in OLD}


def test_estimates_stand_in_for_missing_hourly_history_and_the_alert_says_so():
    video = day_old(20)

    assert launches.judge(video, OLD, NOW) is None
    found = launches.judge(video, OLD, NOW, ESTIMATES)

    assert (found.usual, found.peers, found.estimated) == (200, 5, True)
    assert launches.describe(found, video)["detail"] == (
        "20 views in its first 24 h · usually 200 at that age "
        "(estimated from YouTube's daily figures)"
    )


def test_before_a_full_day_only_hourly_history_counts():
    assert launches.judge(new(20), OLD, NOW, ESTIMATES) is None


def test_hourly_history_wins_and_the_alert_is_unchanged():
    video = day_old(600)
    peers = five_peers()  # 200 views at 24 hours, hour by hour
    wrong = {peer.id: 5000 for peer in peers}

    found = launches.judge(video, peers, NOW, wrong)

    assert found == launches.judge(video, peers, NOW)
    assert not found.estimated


def test_hourly_and_daily_figures_share_one_average():
    earlier = [launch(1, 10, 50), launch(2, 11, 50), *OLD[2:]]  # 100, 100, then 200 x 3
    found = launches.judge(day_old(20), earlier, NOW, ESTIMATES)

    assert (found.usual, found.peers, found.estimated) == (200, 5, True)


def test_the_previous_video_can_be_an_estimate():
    video = day_old(20)
    found = launches.judge(video, OLD[:2], NOW, ESTIMATES)

    assert found.from_previous and found.estimated
    assert (
        "(estimated from YouTube's daily figures) · no average before 5"
        in (launches.describe(found, video)["detail"])
    )


def test_a_long_video_never_counts_for_a_short():
    assert launches.judge(day_old(20, duration=30), OLD, NOW, ESTIMATES) is None


def test_find_passes_the_estimates_on():
    videos = [*OLD, day_old(20)]

    assert set(launches.find(videos, NOW, daily=ESTIMATES)) == {99}
    assert launches.find(videos, NOW, off={1}, daily=ESTIMATES) == {}


# --- Fetching ----------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    moment = [TODAY]
    monkeypatch.setattr(launch_history, "_now", lambda: moment[0])
    return moment


def _run(tmp_path, sql: str, *values) -> None:
    conn = connect(database.URL)
    with conn.transaction():
        conn.execute(sql, values)
    conn.close()


def _publish(tmp_path, video: str, moment: int) -> None:
    text = datetime.fromtimestamp(moment, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    _run(tmp_path, "UPDATE videos SET published_at = %s WHERE platform_id = %s", text, video)


@pytest.fixture
def connected(client, fake_google, tmp_path) -> int:
    """A connected channel: v1 released 10 November at 09:00, v2 on 20 November."""
    channel, _ = test_studio.seed(tmp_path)
    test_studio.sign_in(client, channel)
    _publish(tmp_path, "v1", at(11, 10, 9))
    _publish(tmp_path, "v2", at(11, 20, 9))
    fake_google.launch_rows = [
        ["v1", "2026-11-10", 100],
        ["v1", "2026-11-11", 240],
        ["v2", "2026-11-20", 30],
        ["v2", "2026-11-21", 24],
        ["v1", "2026-11-23", 3],
    ]
    return channel


def _sync(tmp_path, **kwargs) -> list[str]:
    conn = connect(database.URL)
    try:
        return launch_history.sync_all(conn, test_studio.settings_for(tmp_path), **kwargs)
    finally:
        conn.close()


def _stored(tmp_path) -> dict[str, tuple]:
    found = test_studio.rows(
        tmp_path,
        "SELECT v.platform_id, d.release_day_views, d.next_day_views "
        "FROM launch_history_days d JOIN videos v ON v.id = d.video_id",
    )
    return {row[0]: (row[1], row[2]) for row in found}


def _estimates(tmp_path) -> list[int]:
    conn = connect(database.URL)
    try:
        return sorted(launch_history.estimates(conn).values())
    finally:
        conn.close()


def test_launch_days_are_fetched_in_one_query_and_only_once(
    connected, fake_google, tmp_path, clock
):
    assert _sync(tmp_path) == []

    assert _stored(tmp_path) == {"v1": (100, 240), "v2": (30, 24)}
    assert _estimates(tmp_path) == [39, 190]
    (query,) = fake_google.launch_queries
    assert query["filters"] == ["video==v1,v2"]
    assert (query["startDate"], query["endDate"]) == (["2026-11-10"], ["2026-11-28"])

    clock[0] += timedelta(days=1)
    assert _sync(tmp_path) == []
    assert len(fake_google.launch_queries) == 1


def test_a_long_report_is_read_page_by_page(connected, fake_google, tmp_path, monkeypatch):
    monkeypatch.setattr(launch_history, "PAGE", 2)
    _sync(tmp_path)

    assert [q["startIndex"] for q in fake_google.launch_queries] == [["1"], ["3"], ["5"]]
    assert _stored(tmp_path) == {"v1": (100, 240), "v2": (30, 24)}


def test_videos_far_apart_are_asked_apart(connected, fake_google, tmp_path):
    _publish(tmp_path, "v1", at(6, 1, 9))
    _sync(tmp_path)

    assert [q["filters"] for q in fake_google.launch_queries] == [["video==v1"], ["video==v2"]]


def test_a_day_without_a_row_is_zero_only_when_later_days_came(connected, fake_google, tmp_path):
    fake_google.launch_rows = [
        ["v1", "2026-11-10", 100],
        ["v1", "2026-11-14", 1],  # later days of v1: the 11th had no views
        ["v2", "2026-11-20", 30],  # nothing later for v2: the 21st is unknown
        ["v1", "2026-11-23", 1],
    ]
    _sync(tmp_path)

    assert _stored(tmp_path) == {"v1": (100, 0), "v2": (30, None)}
    assert _estimates(tmp_path) == [100]


def test_a_release_day_without_a_row_is_unknown(connected, fake_google, tmp_path):
    # Made public well after `published_at`: the first views come days later.
    fake_google.launch_rows = [["v1", "2026-11-15", 80], ["v2", "2026-11-25", 9]]
    _sync(tmp_path)

    assert _stored(tmp_path)["v1"] == (None, 0)
    assert _estimates(tmp_path) == []


@pytest.mark.parametrize(
    "rows",
    [
        [],  # Google answered nothing
        [["v1", "2026-11-10", 100], ["v1", "2026-11-11", 8]],  # the 11th may be incomplete
    ],
)
def test_days_not_delivered_yet_are_asked_again(connected, fake_google, tmp_path, clock, rows):
    fake_google.launch_rows = rows
    _sync(tmp_path)
    assert _stored(tmp_path) == {}

    _sync(tmp_path)  # not before SYNC_EVERY
    assert len(fake_google.launch_queries) == 1
    clock[0] += timedelta(hours=7)
    _sync(tmp_path)
    assert len(fake_google.launch_queries) == 2


def test_a_recent_video_waits_for_its_days_to_settle(connected, fake_google, tmp_path, clock):
    _publish(tmp_path, "v2", at(12, 6, 9))  # its next day is three days old
    _sync(tmp_path)
    assert fake_google.launch_queries[-1]["filters"] == ["video==v1"]

    clock[0] += timedelta(days=1)
    fake_google.launch_rows = [["v2", "2026-12-06", 5], ["v2", "2026-12-08", 1]]
    _sync(tmp_path)
    assert fake_google.launch_queries[-1]["filters"] == ["video==v2"]
    assert _stored(tmp_path)["v2"] == (5, 0)


def test_a_video_with_hourly_history_or_removed_is_not_asked(connected, fake_google, tmp_path):
    ((video_id,),) = test_studio.rows(tmp_path, "SELECT id FROM videos WHERE platform_id = 'v1'")
    _run(
        tmp_path,
        "INSERT INTO video_snapshots (video_id, taken_at, views) VALUES (%s, %s, 50)",
        video_id,
        at(11, 11, 9),
    )
    _run(tmp_path, "UPDATE videos SET removed_at = '2026-12-01T00:00:00Z' WHERE platform_id='v2'")
    _sync(tmp_path)

    assert fake_google.launch_queries == []


def test_a_changed_release_time_is_asked_again(connected, fake_google, tmp_path, clock):
    _sync(tmp_path)
    _publish(tmp_path, "v2", at(11, 21, 9))
    assert _estimates(tmp_path) == [190]  # the old days are not used meanwhile

    clock[0] += timedelta(days=1)
    fake_google.launch_rows = [["v2", "2026-11-21", 24], ["v2", "2026-11-23", 1]]
    _sync(tmp_path)
    assert _stored(tmp_path)["v2"] == (24, 0)


def test_no_call_without_the_alert_or_without_google(connected, fake_google, tmp_path):
    conn = connect(database.URL)
    with conn.transaction():
        features.set_enabled(conn, connected, {launches.FEATURE: False})
    conn.close()
    assert _sync(tmp_path) == []
    _run(tmp_path, "DELETE FROM google_connections")
    assert _sync(tmp_path) == []
    assert fake_google.launch_queries == []


def test_disconnecting_google_deletes_the_days(client, connected, tmp_path):
    _sync(tmp_path)
    response = client.delete(f"/api/channels/{connected}/google")
    assert response.status_code < 300
    assert _stored(tmp_path) == {}


def test_an_error_is_kept_and_the_sync_tried_again(connected, fake_google, tmp_path):
    fake_google.launch_error = google.GoogleError("Google error 500: later", 500)
    assert _sync(tmp_path) == ["Google error 500: later"]
    ((synced, error),) = test_studio.rows(
        tmp_path, "SELECT synced_at, error FROM launch_history_syncs"
    )
    assert (synced, error) == (None, "Google error 500: later")

    fake_google.launch_error = None
    assert _sync(tmp_path) == []
    assert _stored(tmp_path)


def test_a_refused_connection_asks_to_reconnect(connected, fake_google, tmp_path):
    fake_google.launch_error = google.GoogleError("Google error 401: no", 401)

    assert _sync(tmp_path) == ["Google no longer accepts this connection. Connect again."]
    ((flag,),) = test_studio.rows(tmp_path, "SELECT needs_reconnect FROM google_connections")
    assert flag == 1
    assert _sync(tmp_path) == []


def test_the_hourly_refresh_fetches_them(connected, fake_google, tmp_path, monkeypatch):
    monkeypatch.setattr(scheduler.videos, "refresh_youtube_videos", lambda *a: _no_refresh())
    conn = connect(database.URL)
    scheduler.run_once(conn, "key", test_studio.settings_for(tmp_path))
    conn.close()

    assert _stored(tmp_path) == {"v1": (100, 240), "v2": (30, 24)}


def _no_refresh():
    return scheduler.videos.RefreshResult()


def test_the_overview_and_the_summary_use_them(connected, tmp_path):
    _sync(tmp_path)
    now = int(TODAY.timestamp())
    published = now - 30 * HOUR
    conn = connect(database.URL)
    with conn.transaction():
        video_id = conn.execute(
            "INSERT INTO videos (account_id, platform_id, title, published_at, views, synced_at) "
            "SELECT id, 'fresh', 'Fresh one', %s, 900, %s FROM accounts RETURNING id",
            (
                datetime.fromtimestamp(published, UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                TODAY.strftime("%Y-%m-%dT%H:%M:%SZ"),
            ),
        ).fetchone()[0]
        conn.executemany(
            "INSERT INTO video_snapshots (video_id, taken_at, views) VALUES (%s, %s, %s)",
            [(video_id, published + HOUR, 5), (video_id, published + DAY, 800)],
        )
    refresh = {"enabled": True, "last_run": None, "next_run_at": None}
    today = overview.build(conn, refresh, now)["today"]
    summary = discord._launches(conn, now)
    conn.close()

    assert today[0]["kind"] == "launch_above"
    assert "estimated from YouTube's daily figures" in today[0]["detail"]
    assert "estimated from YouTube's daily figures" in summary[connected][0]["detail"]
