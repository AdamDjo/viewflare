"""Change log: titles and thumbnails seen different from the last known ones."""

from datetime import date

import database
import pytest
from test_videos import LORE, FakeYouTube, add_channel, make_client, video_item

from viewflare.content import changes
from viewflare.core import features
from viewflare.jobs import scheduler
from viewflare.platforms import youtube


@pytest.fixture
def fake(monkeypatch):
    api = FakeYouTube({LORE: [video_item("v1", "2026-12-01T18:00:00Z")]})
    monkeypatch.setattr(youtube, "get_json", api)
    return api


def refresh(tmp_path):
    database.let_time_pass()
    conn = database.connect()
    try:
        scheduler.videos.refresh_youtube_videos(conn, "test-key")
    finally:
        conn.close()


def rows(tmp_path, sql, params=()):
    conn = database.connect()
    try:
        return [dict(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


def rename(fake, title=None, thumbnail=None):
    item = fake.uploads[LORE][0]
    if title:
        item["snippet"]["title"] = title
    if thumbnail:
        item["snippet"]["thumbnails"]["medium"]["url"] = thumbnail


def test_the_first_fetch_of_a_video_records_nothing(tmp_path, fake):
    with make_client(tmp_path):
        add_channel(tmp_path, "Lore", LORE)
        refresh(tmp_path)
    assert rows(tmp_path, "SELECT * FROM video_changes") == []


def test_a_new_title_and_a_new_thumbnail_are_recorded_once(tmp_path, fake):
    with make_client(tmp_path):
        add_channel(tmp_path, "Lore", LORE)
        refresh(tmp_path)
        refresh(tmp_path)  # nothing moved: nothing recorded
        assert rows(tmp_path, "SELECT * FROM video_changes") == []
        rename(fake, title="A better title", thumbnail="https://i.ytimg.example/new.jpg")
        refresh(tmp_path)
        refresh(tmp_path)  # the new values are now the known ones
    found = rows(tmp_path, "SELECT field, old_value, new_value FROM video_changes ORDER BY id")
    assert found == [
        {"field": "title", "old_value": "Video v1", "new_value": "A better title"},
        {
            "field": "thumbnail",
            "old_value": "https://i.ytimg.example/v1.jpg",
            "new_value": "https://i.ytimg.example/new.jpg",
        },
    ]


def test_nothing_is_recorded_when_the_feature_is_off_for_the_channel(tmp_path, fake):
    with make_client(tmp_path):
        channel = add_channel(tmp_path, "Lore", LORE)
        conn = database.connect()
        with conn.transaction():
            features.set_enabled(conn, channel, {"change_log": False})
        conn.close()
        refresh(tmp_path)
        rename(fake, title="Another title")
        refresh(tmp_path)
    assert rows(tmp_path, "SELECT * FROM video_changes") == []


def test_find_changes_ignores_new_videos_and_missing_thumbnails():
    def fetched(video_id, title, thumbnail):
        return youtube.YouTubeVideo(video_id, title, "2026-12-01T00:00:00Z", thumbnail, 60, 1, 1, 1)

    known = {"a": ("Old", "t1"), "b": ("Same", None)}
    found = changes.find_changes(
        known, [fetched("a", "New", "t1"), fetched("b", "Same", "t2"), fetched("c", "Fresh", "t3")]
    )
    assert found == [("a", "title", "Old", "New")]


def day(n):
    return date(2026, 12, n)


def test_ctr_compares_the_same_number_of_days_on_each_side():
    # Impressions 1000 a day. Before the change (day 10): 5% on days 7-9; after: 8%.
    days = {day(d): (1000, 50.0) for d in (7, 8, 9)}
    days[day(10)] = (1000, 999.0)  # the day of the change is left out
    days.update({day(d): (1000, 80.0) for d in (11, 12, 13, 14, 15)})
    result = changes.ctr_around(days, day(10))
    assert result["status"] == "ok"
    assert result["days"] == 3  # only 3 days before, so only 3 after
    assert result["before"] == pytest.approx(0.05)
    assert result["after"] == pytest.approx(0.08)


def test_ctr_weights_days_by_impressions_and_stops_at_seven_days():
    days = {day(d): (100, 10.0) for d in range(1, 10)}  # 10% over 9 days before
    days[day(9)] = (900, 90.0)
    days.update({day(d): (200, 40.0) for d in range(11, 20)})  # 20% after
    result = changes.ctr_around(days, day(10))
    assert result["days"] == 7
    assert result["before"] == pytest.approx(0.10)
    assert result["after"] == pytest.approx(0.20)


def test_ctr_leaves_out_every_day_the_change_may_have_happened_on():
    days = {day(n): (1000, 50.0 if n < 9 else 90.0) for n in range(7, 14)}

    result = changes.ctr_around(days, day(10), first_day=day(9))

    assert (result["before"], result["days"]) == (0.05, 2)


def test_ctr_does_not_cross_another_change_of_the_same_video():
    days = {day(d): (100, 5.0) for d in (6, 7, 8, 9)}
    days.update({day(d): (100, 20.0) for d in (11, 12, 13, 14)})
    result = changes.ctr_around(days, day(10), after_limit=day(13), before_limit=day(7))
    assert result["days"] == 2  # days 8, 9 and 11, 12


@pytest.mark.parametrize(
    "days",
    [
        {},
        {day(8): (100, 5.0)},  # nothing after
        {day(12): (100, 5.0)},  # nothing before
        {day(10): (100, 5.0), day(11): (100, 5.0)},  # only the day of the change before
        {day(9): (0, 0.0), day(11): (100, 5.0)},  # no impression before
    ],
)
def test_ctr_says_not_enough_data_when_a_side_is_missing(days):
    assert changes.ctr_around(days, day(10))["status"] == "not_enough_data"


def add_google(tmp_path, with_days=True):
    conn = database.connect()
    with conn.transaction():
        account = conn.execute("SELECT id FROM accounts").fetchone()["id"]
        conn.execute(
            "INSERT INTO google_connections (account_id, refresh_token, scope) "
            "VALUES (%s, 'x', 'y')",
            (account,),
        )
        if with_days:
            # Google writes days as 20261201: the day of the change is 2026-12-10.
            for d, clicks in ((8, 50), (9, 50), (11, 90), (12, 90), (13, 90)):
                conn.execute(
                    "INSERT INTO video_reach_days VALUES (%s, 'v1', %s, 1000, %s)",
                    (account, f"202612{d:02d}", clicks),
                )
        conn.execute(
            "UPDATE video_changes SET detected_at = '2026-12-10T08:00:00Z', "
            "seen_before_at = '2026-12-10T07:00:00Z'"
        )
    conn.close()


def one_change(tmp_path, fake):
    add_channel(tmp_path, "Lore", LORE)
    refresh(tmp_path)
    rename(fake, title="A better title")
    refresh(tmp_path)


def test_the_page_lists_a_change_with_its_ctr_before_and_after(tmp_path, fake):
    with make_client(tmp_path) as client:
        one_change(tmp_path, fake)
        add_google(tmp_path)
        body = client.get("/api/changes").json()
    (channel,) = body["channels"]
    (change,) = channel["changes"]
    assert change["field"] == "title"
    assert change["new_value"] == "A better title"
    assert change["video_url"] == "https://www.youtube.com/watch?v=v1"
    assert change["ctr"]["status"] == "ok"
    assert change["ctr"]["days"] == 2
    assert change["ctr"]["before"] == pytest.approx(0.05)
    assert change["ctr"]["after"] == pytest.approx(0.09)


def test_the_page_says_so_when_google_is_not_connected_or_data_is_missing(tmp_path, fake):
    with make_client(tmp_path) as client:
        one_change(tmp_path, fake)
        assert (
            client.get("/api/changes").json()["channels"][0]["changes"][0]["ctr"]["status"]
            == "no_studio"
        )
        add_google(tmp_path, with_days=False)
        assert (
            client.get("/api/changes").json()["channels"][0]["changes"][0]["ctr"]["status"]
            == "not_enough_data"
        )


def test_a_channel_without_changes_or_with_the_feature_off_is_not_listed(tmp_path, fake):
    with make_client(tmp_path) as client:
        channel = add_channel(tmp_path, "Lore", LORE)
        refresh(tmp_path)
        assert client.get("/api/changes").json() == {"channels": []}
        rename(fake, title="A better title")
        refresh(tmp_path)
        assert len(client.get("/api/changes").json()["channels"]) == 1
        conn = database.connect()
        with conn.transaction():
            features.set_enabled(conn, channel, {"change_log": False})
        conn.close()
        assert client.get("/api/changes").json() == {"channels": []}
