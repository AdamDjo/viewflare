from datetime import UTC, datetime, timedelta

import database
import test_studio

from viewflare.analytics import traffic
from viewflare.core.db import connect
from viewflare.platforms import google

# The Studio tests' fake Google and app, shared as fixtures.
client = test_studio.client
fake_google = test_studio.fake_google


def _sync(tmp_path, **kwargs) -> list[str]:
    conn = connect(database.URL)
    try:
        return traffic.sync_all(conn, test_studio.settings_for(tmp_path), **kwargs)
    finally:
        conn.close()


def test_google_codes_become_plain_sources_most_views_first():
    split = traffic.group(
        [
            ("RELATED_VIDEO", 50),
            ("YT_SEARCH", 200),
            ("EXT_URL", 10),
            ("NO_LINK_EMBEDDED", 5),
            ("SHORTS", 0),
            ("SOMETHING_NEW", 7),
            ("NOTIFICATION", 3),
        ]
    )
    assert split == [
        {"source": "search", "label": "Search", "views": 200},
        {"source": "suggested", "label": "Suggested videos", "views": 50},
        {"source": "external", "label": "External", "views": 15},
        {"source": "other", "label": "Other", "views": 10},
    ]


def test_sync_fetches_the_channel_and_each_video(client, fake_google, tmp_path):
    channel, _ = test_studio.seed(tmp_path)
    test_studio.sign_in(client, channel)
    assert _sync(tmp_path) == []
    filters = [query.get("filters", [None])[0] for query in fake_google.traffic_queries]
    assert filters[0] is None  # the whole channel first
    assert sorted(filters[1:]) == ["video==v1", "video==v2"]
    assert all(query["metrics"] == ["views"] for query in fake_google.traffic_queries)
    assert fake_google.traffic_queries[0]["startDate"] == [
        "2026-10-31"
    ]  # a day early: Pacific time

    body = client.get("/api/traffic").json()["channels"][0]
    assert body["connected"] and body["enabled"] and body["synced_at"]
    assert body["total"][0] == {"source": "search", "label": "Search", "views": 600}
    assert [s["source"] for s in body["total"]] == ["search", "suggested", "other"]
    assert len(body["videos"]) == 2


def test_sync_is_throttled_and_recent_videos_are_not_fetched_twice(client, fake_google, tmp_path):
    channel, _ = test_studio.seed(tmp_path)
    test_studio.sign_in(client, channel)
    _sync(tmp_path)
    fake_google.traffic_queries.clear()
    _sync(tmp_path)
    assert fake_google.traffic_queries == []  # synced less than SYNC_EVERY ago
    _sync(tmp_path, force=True)
    # Forced: the channel again, but no video fetched in the last hours.
    assert [q.get("filters") for q in fake_google.traffic_queries] == [None]


def test_old_videos_are_fetched_again_after_a_week(client, fake_google, tmp_path):
    channel, account = test_studio.seed(tmp_path)
    test_studio.sign_in(client, channel)
    _sync(tmp_path)
    conn = connect(database.URL)
    week_ago = (datetime.now(UTC) - timedelta(days=8)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with conn.transaction():
        conn.execute("UPDATE traffic_fetches SET fetched_at = %s", (week_ago,))
    conn.close()
    fake_google.traffic_queries.clear()
    _sync(tmp_path, force=True)
    assert len(fake_google.traffic_queries) == 3


def test_a_video_released_today_is_not_asked_yet(client, fake_google, tmp_path):
    channel, account = test_studio.seed(tmp_path)
    conn = connect(database.URL)
    today = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    with conn.transaction():
        conn.execute("UPDATE videos SET published_at = %s WHERE platform_id = 'v2'", (today,))
    conn.close()
    test_studio.sign_in(client, channel)
    _sync(tmp_path)
    filters = [q.get("filters", [None])[0] for q in fake_google.traffic_queries]
    assert "video==v2" not in filters


def test_a_channel_with_traffic_sources_off_is_never_called(client, fake_google, tmp_path):
    channel, _ = test_studio.seed(tmp_path)
    test_studio.sign_in(client, channel)
    client.patch(f"/api/channels/{channel}/features", json={"features": {"traffic_sources": False}})
    fake_google.traffic_queries.clear()
    assert _sync(tmp_path, force=True) == []
    assert fake_google.traffic_queries == []
    assert client.get("/api/traffic").json()["channels"][0]["enabled"] is False


def test_without_google_the_channel_is_listed_with_nothing(client, tmp_path):
    test_studio.seed(tmp_path)
    body = client.get("/api/traffic").json()["channels"]
    assert body == [
        {
            "id": body[0]["id"],
            "name": "Lore",
            "enabled": True,
            "connected": False,
            "needs_reconnect": False,
            "synced_at": None,
            "error": None,
            "total": [],
            "videos": {},
        }
    ]


def test_a_failing_call_is_kept_and_reported(client, fake_google, tmp_path, monkeypatch):
    channel, _ = test_studio.seed(tmp_path)
    test_studio.sign_in(client, channel)

    def broken(*args, **kwargs):
        raise google.GoogleError("Can't reach Google (URLError).")

    monkeypatch.setattr(google, "send", broken)
    assert _sync(tmp_path, force=True) == ["Can't reach Google (URLError)."]
    body = client.get("/api/traffic").json()["channels"][0]
    assert body["error"] == "Can't reach Google (URLError)."


def test_disconnecting_google_deletes_the_traffic_rows(client, fake_google, tmp_path):
    channel, _ = test_studio.seed(tmp_path)
    test_studio.sign_in(client, channel)
    _sync(tmp_path)
    assert test_studio.rows(tmp_path, "SELECT * FROM traffic_views")
    client.delete(f"/api/channels/{channel}/google")
    for table in ("traffic_views", "traffic_fetches", "traffic_syncs"):
        assert test_studio.rows(tmp_path, f"SELECT * FROM {table}") == []


def test_one_refused_video_does_not_block_the_others(client, fake_google, tmp_path):
    channel, _ = test_studio.seed(tmp_path)
    test_studio.sign_in(client, channel)
    answer = fake_google.__call__

    def refuse_v1(method, url, **kwargs):
        if "video%3D%3Dv1" in url:
            raise google.GoogleError("Google error 403: forbidden", 403)
        return answer(method, url, **kwargs)

    google.send = refuse_v1
    try:
        assert _sync(tmp_path) == []
    finally:
        google.send = fake_google
    fetches = test_studio.rows(tmp_path, "SELECT * FROM traffic_fetches")
    assert {r["video_platform_id"] for r in fetches} == {
        "",
        "v1",
        "v2",
    }
    assert test_studio.rows(tmp_path, "SELECT * FROM traffic_views WHERE video_platform_id = 'v2'")


def test_an_empty_answer_keeps_the_stored_split(client, fake_google, tmp_path):
    channel, _ = test_studio.seed(tmp_path)
    test_studio.sign_in(client, channel)
    _sync(tmp_path)
    fake_google.traffic_rows = []
    _sync(tmp_path, force=True)
    assert client.get("/api/traffic").json()["channels"][0]["total"]
