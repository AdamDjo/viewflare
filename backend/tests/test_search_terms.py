import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
import test_studio

from viewflare.analytics import search_terms
from viewflare.core.db import connect
from viewflare.jobs import scheduler
from viewflare.platforms import google

# The Studio tests' fake Google and app, shared as fixtures.
client = test_studio.client
fake_google = test_studio.fake_google
rows, seed, settings_for, sign_in = (
    test_studio.rows,
    test_studio.seed,
    test_studio.settings_for,
    test_studio.sign_in,
)

CHANNEL_TERMS = [["wow classic", 120], ["wow forever", 80], ["", 9], ["odd"], ["lore", 0]]
VIDEO_TERMS = [["hardcore guide", 40], ["wow classic", 25]]


@pytest.fixture
def search_google(fake_google, monkeypatch):
    """The Studio fake, which also answers the search terms report."""
    state = {"queries": [], "channel": CHANNEL_TERMS, "video": VIDEO_TERMS, "refuse": {}}

    def send(method, url, *, token=None, form=None, body=None) -> bytes:
        query = parse_qs(urlparse(url).query)
        if url.startswith(google.ANALYTICS_URL) and query.get("dimensions") == [
            "insightTrafficSourceDetail"
        ]:
            state["queries"].append(query)
            scope = query["filters"][0]
            for video, error in state["refuse"].items():
                if scope.startswith(f"video=={video};"):
                    raise google.GoogleError(*error)
            rows = state["video"] if scope.startswith("video==") else state["channel"]
            return json.dumps({"rows": rows}).encode()
        return fake_google(method, url, token=token, form=form, body=body)

    monkeypatch.setattr(google, "send", send)
    return state


def _sync(tmp_path, **kwargs) -> list[str]:
    conn = connect(tmp_path / "viewflare.db")
    try:
        return search_terms.sync_all(conn, settings_for(tmp_path), **kwargs)
    finally:
        conn.close()


def _filters(state) -> list[str]:
    return [query["filters"][0] for query in state["queries"]]


def test_sync_asks_for_youtube_search_terms_of_the_channel_and_each_video(
    client, search_google, tmp_path
):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    assert _sync(tmp_path) == []

    filters = _filters(search_google)
    assert filters[0] == "insightTrafficSourceType==YT_SEARCH"  # the whole channel first
    assert sorted(filters[1:]) == [
        "video==v1;insightTrafficSourceType==YT_SEARCH",
        "video==v2;insightTrafficSourceType==YT_SEARCH",
    ]
    for query in search_google["queries"]:
        assert query["metrics"] == ["views"]
        assert query["sort"] == ["-views"]
        assert query["maxResults"] == ["25"]
    yesterday = (datetime.now(UTC) - timedelta(days=1)).date()
    channel_query = search_google["queries"][0]
    assert channel_query["endDate"] == [yesterday.isoformat()]
    assert channel_query["startDate"] == [(yesterday - timedelta(days=27)).isoformat()]
    assert search_google["queries"][1]["startDate"] == ["2026-10-31"]  # a day early: Pacific

    body = client.get("/api/search-terms").json()["channels"][0]
    assert body["connected"] and body["enabled"] and body["synced_at"]
    assert body["days"] == 28
    # Empty terms, zero views and broken rows are left out.
    assert body["total"] == [
        {"term": "wow classic", "views": 120},
        {"term": "wow forever", "views": 80},
    ]
    assert len(body["videos"]) == 2
    first = next(iter(body["videos"].values()))
    assert first == [
        {"term": "hardcore guide", "views": 40},
        {"term": "wow classic", "views": 25},
    ]


def test_sync_is_throttled_and_recent_videos_are_not_fetched_twice(client, search_google, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    _sync(tmp_path)
    search_google["queries"].clear()
    _sync(tmp_path)
    assert search_google["queries"] == []  # synced less than SYNC_EVERY ago
    _sync(tmp_path, force=True)
    # Forced: the channel again, but no video fetched in the last hours.
    assert _filters(search_google) == ["insightTrafficSourceType==YT_SEARCH"]


def test_old_videos_are_fetched_again_after_a_week(client, search_google, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    _sync(tmp_path)
    week_ago = (datetime.now(UTC) - timedelta(days=8)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn = connect(tmp_path / "viewflare.db")
    with conn:
        conn.execute("UPDATE search_term_fetches SET fetched_at = ?", (week_ago,))
    conn.close()
    search_google["queries"].clear()
    _sync(tmp_path, force=True)
    assert len(search_google["queries"]) == 3


def test_a_channel_with_search_terms_off_is_never_called(client, search_google, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    client.patch(f"/api/channels/{channel}/features", json={"features": {"search_terms": False}})
    assert _sync(tmp_path, force=True) == []
    assert search_google["queries"] == []
    assert client.get("/api/search-terms").json()["channels"][0]["enabled"] is False


def test_without_google_the_channel_is_listed_with_nothing(client, tmp_path):
    seed(tmp_path)
    body = client.get("/api/search-terms").json()["channels"]
    assert body == [
        {
            "id": body[0]["id"],
            "name": "Lore",
            "enabled": True,
            "connected": False,
            "needs_reconnect": False,
            "synced_at": None,
            "error": None,
            "days": 28,
            "total": [],
            "videos": {},
        }
    ]


def test_one_refused_video_does_not_block_the_others(client, search_google, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    search_google["refuse"]["v1"] = ("Google error 400: bad request", 400)
    assert _sync(tmp_path) == []
    fetched = {r["video_platform_id"] for r in rows(tmp_path, "SELECT * FROM search_term_fetches")}
    assert fetched == {"", "v1", "v2"}
    assert rows(tmp_path, "SELECT * FROM search_terms WHERE video_platform_id = 'v2'")
    assert not rows(tmp_path, "SELECT * FROM search_terms WHERE video_platform_id = 'v1'")


def test_a_quota_error_stops_the_sync_and_is_shown(client, search_google, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    for video in ("v1", "v2"):
        search_google["refuse"][video] = ("Google error 403: quotaExceeded", 403)
    assert _sync(tmp_path) == ["Google error 403: quotaExceeded"]
    assert len(search_google["queries"]) == 2  # the channel, then the first video only
    body = client.get("/api/search-terms").json()["channels"][0]
    assert body["error"] == "Google error 403: quotaExceeded"
    assert body["total"]  # what was fetched before the error is kept


def test_disconnecting_google_deletes_the_terms(client, search_google, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    _sync(tmp_path)
    assert rows(tmp_path, "SELECT * FROM search_terms")
    client.delete(f"/api/channels/{channel}/google")
    for table in ("search_terms", "search_term_fetches", "search_term_syncs"):
        assert rows(tmp_path, f"SELECT * FROM {table}") == []


def test_the_hourly_refresh_syncs_the_search_terms(client, search_google, tmp_path, monkeypatch):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    monkeypatch.setattr(scheduler.videos, "refresh_youtube_videos", lambda *a: _no_refresh())
    monkeypatch.setattr(scheduler.comments, "sync_all", lambda *a: [])
    conn = connect(tmp_path / "viewflare.db")
    try:
        assert scheduler.run_once(conn, "key", settings_for(tmp_path))
    finally:
        conn.close()
    assert _filters(search_google)[0] == "insightTrafficSourceType==YT_SEARCH"


def _no_refresh():
    return scheduler.videos.RefreshResult(refreshed=1, errors=[])


def test_the_channel_terms_are_cleared_when_nobody_searched_lately(client, search_google, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    _sync(tmp_path)
    search_google["channel"] = []
    search_google["video"] = []
    _sync(tmp_path, force=True)
    body = client.get("/api/search-terms").json()["channels"][0]
    assert body["total"] == []  # the 28-day window moved on
    assert body["videos"]  # a video's terms are kept


def test_a_lost_connection_is_not_kept_as_an_error(client, search_google, tmp_path, monkeypatch):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)

    def revoked(*args, **kwargs):
        raise google.GoogleError("Google error 401: unauthorized", 401)

    monkeypatch.setattr(google, "send", revoked)
    assert _sync(tmp_path, force=True) == [
        "Google no longer accepts this connection. Connect again."
    ]
    body = client.get("/api/search-terms").json()["channels"][0]
    assert body["needs_reconnect"] is True
    assert body["error"] is None and body["synced_at"] is None
