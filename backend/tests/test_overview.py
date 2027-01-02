"""The Overview page: windows of views, the Today list, advice and the lineup."""

from datetime import UTC, datetime

import database
import pytest
from fastapi.testclient import TestClient
from test_videos import LORE, RAID, FakeYouTube, add_channel, make_client, video_item

from viewflare.analytics import overview, publishing_time
from viewflare.app import create_app
from viewflare.content.history import DAY, HOUR
from viewflare.core.config import Settings
from viewflare.core.db import connect
from viewflare.platforms import youtube

NOW = int(datetime.now(UTC).timestamp())


def iso(seconds: int) -> str:
    return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_video(age: int, points: dict[int, int] | None = None, **values) -> overview.Video:
    """A video released `age` seconds ago, with views at `{seconds before NOW: views}`."""
    fields = {
        "id": 1,
        "channel_id": 1,
        "account_id": 1,
        "platform_id": "v",
        "title": "Video",
        "thumbnail_url": None,
        "published": NOW - age,
        "duration": 600,
        "views": 100,
        "views_24h": None,
        "rising": False,
        "score": None,
        "synced": NOW,
        "points": sorted((NOW - ago, views) for ago, views in (points or {}).items()),
    }
    return overview.Video(**(fields | values))


@pytest.mark.parametrize(
    ("age", "points", "expected"),
    [
        (30 * DAY, {8 * DAY: 40, 6 * DAY: 60, 0: 100}, (50, True)),  # read between snapshots
        (30 * DAY, {20 * DAY: 40, 0: 100}, (21, False)),  # a hole where the week starts
        (30 * DAY, {20 * DAY: 40, 9 * DAY: 60}, (0, False)),  # nothing recent
        (3 * DAY, {0: 70}, (70, True)),  # released inside the window
        (30 * DAY, {DAY: 90, 0: 100}, (10, False)),  # history too short
        (30 * DAY, {}, (None, False)),
    ],
)
def test_gain_over_a_week(age, points, expected):
    assert overview.gain(make_video(age, points), NOW - 7 * DAY, NOW) == expected


def test_a_video_without_a_view_count_does_not_block_totals():
    counted = make_video(3 * DAY, {0: 70})
    hidden = make_video(30 * DAY, views=None)

    assert overview.total_gain([counted, hidden], NOW - 7 * DAY, NOW) == (70, True)


def timed_launch(days_ago: int, hour: int, first_day_views: int, **values) -> overview.Video:
    published = (NOW // DAY - days_ago) * DAY + hour * HOUR
    age = NOW - published
    return make_video(age, {age - DAY: first_day_views}, **values)


def test_publishing_time_uses_first_day_views_from_the_same_channel_and_format():
    videos = [
        timed_launch(day, 18, count, views=10_000)
        for day, count in zip((4, 5, 6), (90, 100, 1000), strict=True)
    ]
    videos += [timed_launch(day, 10, 40, views=25_000) for day in (7, 8, 9)]
    videos += [timed_launch(day, 10, 1000, duration=60) for day in (10, 11, 12)]
    videos += [timed_launch(day, 10, 1000, account_id=2) for day in (13, 14, 15)]
    videos += [timed_launch(16, 3, 1000)]
    videos += [make_video(10 * DAY, {0: 9999})]

    assert publishing_time.recommend(videos, NOW) == {
        "status": "recommended",
        "start_hour": 16,
        "end_hour": 20,
        "format": "long",
        "views": 100,
        "launches": 3,
        "other_views": 40,
        "other_launches": 3,
    }


def test_publishing_time_needs_comparable_windows_and_a_clear_difference():
    videos = [timed_launch(day, 18, 50) for day in (4, 5, 6)]
    videos += [timed_launch(day, 10, 45) for day in (7, 8)]
    assert publishing_time.recommend(videos, NOW) == {"status": "insufficient_history"}

    videos += [timed_launch(9, 10, 45)]
    assert publishing_time.recommend(videos, NOW) == {"status": "no_clear_window"}


@pytest.fixture
def fake_youtube(monkeypatch):
    old = iso(NOW - 40 * DAY)
    fake = FakeYouTube(
        {
            LORE: [
                video_item("new", iso(NOW - 10 * HOUR), viewCount="9"),
                video_item("slow", iso(NOW - 3 * DAY), viewCount="17"),
                video_item("hot", old, viewCount="900"),
            ],
            RAID: [video_item("raid", old, viewCount="50")],
        }
    )
    monkeypatch.setattr(youtube, "get_json", fake)
    return fake


def test_empty_overview(tmp_path):
    with make_client(tmp_path) as client:
        body = client.get("/api/overview").json()

    assert (body["channels"], body["today"], body["updated_at"]) == ([], [], None)


def test_overview_respects_the_publishing_time_switch_per_channel(tmp_path):
    with make_client(tmp_path) as client:
        disabled = add_channel(tmp_path, "Lore", LORE)
        enabled = add_channel(tmp_path, "Raid", RAID)
        client.patch(
            f"/api/channels/{disabled}/features", json={"features": {"publishing_time": False}}
        ).raise_for_status()
        channels = {row["id"]: row for row in client.get("/api/overview").json()["channels"]}

    assert channels[disabled]["publishing_time"] is None
    assert channels[enabled]["publishing_time"] == {"status": "insufficient_history"}


def test_overview_reads_only_the_database(tmp_path, fake_youtube):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Raid", RAID)
        add_channel(tmp_path, "Lore", LORE)
        add_channel(tmp_path, "Old", None, archived=True)
        client.post("/api/videos/refresh")
        calls = len(fake_youtube.calls)
        connection = connect(database.URL)
        with connection.transaction():
            connection.execute("UPDATE videos SET score = 0.3 WHERE platform_id = 'slow'")
            connection.execute(
                "UPDATE videos SET rising = true, views_24h = 120 WHERE platform_id = 'hot'"
            )
        connection.close()
        body = client.get("/api/overview").json()

    assert len(fake_youtube.calls) == calls
    assert [item["kind"] for item in body["today"]] == ["rising", "sinking", "problem"]
    cards = {card["name"]: card for card in body["channels"]}
    assert cards["Lore"]["video"]["reason"] == "Rising now: +120 views in 24 h"
    since = overview._date(datetime.fromtimestamp(NOW - 40 * DAY, UTC).date())
    assert cards["Raid"]["verdict"]["reason"] == f"No new video since {since}"
    lore = cards["Lore"]  # no two periods of history yet: nothing to compare
    assert (lore["source"], lore["change"], lore["net_subscribers"]) == ("public", None, None)
    assert body["updated_at"] is not None


def test_today_puts_a_refused_key_first_and_leaves_new_videos_out(tmp_path, fake_youtube):
    fake_youtube.uploads[LORE] += [
        video_item(f"n{i}", iso(NOW - HOUR), viewCount="1") for i in range(8)
    ]
    settings = Settings(database_url=database.URL, data_dir=tmp_path, youtube_api_key="test-key")
    with TestClient(create_app(settings), base_url="http://localhost") as client:
        add_channel(tmp_path, "Lore", LORE)
        client.post("/api/videos/refresh")
        connection = connect(database.URL)
        with connection.transaction():
            connection.execute(
                "UPDATE accounts SET videos_error = 'YouTube API error 400: API key not valid.'"
            )
        connection.close()
        today = client.get("/api/overview").json()["today"]

    assert len(today) <= overview.TODAY_LIMIT
    assert today[0]["title"] == "YouTube refused your API key"
    # A video that just came out asks for nothing: it is not on the list.
    assert "launch" not in [item["kind"] for item in today]


@pytest.mark.parametrize(
    ("statistics", "expected"),
    [
        ({"subscriberCount": "212"}, 212),
        ({"subscriberCount": "0", "hiddenSubscriberCount": True}, None),
        ({}, None),
    ],
)
def test_subscribers_come_with_the_refresh(tmp_path, monkeypatch, statistics, expected):
    fake = FakeYouTube({RAID: []})

    def with_statistics(url, api_key):
        reply = fake(url, api_key)
        if "/channels?" in url:
            reply["items"][0]["statistics"] = statistics
        return reply

    monkeypatch.setattr(youtube, "get_json", with_statistics)
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Raid", RAID)
        client.post("/api/videos/refresh")
        card = client.get("/api/overview").json()["channels"][0]

    assert card["subscribers"] == expected


def test_the_same_error_on_many_accounts_is_one_line():
    accounts = [
        {
            "videos_error": "Can't reach the YouTube API.",
            "channel_id": 1,
            "channel_name": name,
            "videos_synced_at": None,
        }
        for name in ("A", "B", "C")
    ]
    urgent, _ = overview._problems(accounts, {"enabled": True, "last_run": None})

    assert [item["title"] for item in urgent] == ["3 accounts could not be refreshed"]


@pytest.mark.parametrize(("synced", "shown"), [(iso(NOW - 2 * HOUR), 1), (iso(NOW), 0)])
def test_a_failed_run_is_forgotten_after_a_later_refresh(synced, shown):
    accounts = [{"videos_error": None, "channel_name": "A", "videos_synced_at": synced}]
    run = {
        "ok": False,
        "message": "boom",
        "started_at": iso(NOW - HOUR),
        "finished_at": iso(NOW - HOUR),
    }

    urgent, _ = overview._problems(accounts, {"enabled": True, "last_run": run})

    assert len(urgent) == shown


def test_overview_follows_the_channel_and_period_filter(tmp_path, fake_youtube):
    with make_client(tmp_path) as client:
        raid = add_channel(tmp_path, "Raid", RAID)
        lore = add_channel(tmp_path, "Lore", LORE)
        old = add_channel(tmp_path, "Old", None, archived=True)
        client.post("/api/videos/refresh")
        one = client.get(f"/api/overview?channel_id={lore}&period=7").json()
        everything = client.get("/api/overview?period=90").json()
        for unknown in (old, 999):
            fallback = client.get(f"/api/overview?channel_id={unknown}&period=90").json()
            assert len(fallback["channels"]) == 2
        refused = client.get("/api/overview?period=30").status_code

    assert [card["id"] for card in one["channels"]] == [lore]
    assert {item["channel_id"] for item in one["today"]} <= {lore, None}
    assert {card["id"] for card in everything["channels"]} == {raid, lore}
    assert refused == 422


def test_today_links_stay_in_the_app(tmp_path, fake_youtube):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        client.post("/api/videos/refresh")
        today = client.get("/api/overview").json()["today"]

    assert today
    for item in today:
        assert item["href"].startswith("#/") and item["action"]["href"].startswith("#/")


def test_filter_channels_flags_the_ones_with_something_to_do(tmp_path, fake_youtube):
    with make_client(tmp_path) as client:
        lore = add_channel(tmp_path, "Lore", LORE)
        quiet = add_channel(tmp_path, "Quiet", None)
        add_channel(tmp_path, "Old", None, archived=True)
        client.post("/api/videos/refresh")
        connection = connect(database.URL)
        with connection.transaction():
            connection.execute("UPDATE videos SET rising = true WHERE platform_id = 'hot'")
        connection.close()
        menu = client.get("/api/filter-channels").json()

    assert [(row["id"], row["needs_look"]) for row in menu] == [(lore, True), (quiet, False)]
