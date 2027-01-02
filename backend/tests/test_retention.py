import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import database
import pytest
import test_studio

from viewflare.analytics import retention
from viewflare.core.db import connect
from viewflare.platforms import google

# The Studio tests' fake Google, app and helpers.
client = test_studio.client
fake_google = test_studio.fake_google
rows, seed = test_studio.rows, test_studio.seed
settings_for, sign_in = test_studio.settings_for, test_studio.sign_in

# A fake curve: 100% at the start, a steep fall at 50%, a small one at 80%.
CURVE = [
    [0.01, 1.0, 0.6],
    [0.02, 0.7, 0.6],  # the intro fall: ignored
    [0.25, 0.65, 0.6],
    [0.5, 0.6, 0.6],
    [0.51, 0.4, 0.4],  # the biggest drop
    [0.8, 0.35, 0.7],
    [0.99, 0.1, 0.7],  # the end screen fall: ignored
]


@pytest.fixture
def retention_google(fake_google, monkeypatch):
    """Answers the retention queries; every other call goes to the Studio fake."""
    state = {"queries": [], "curves": {"v1": CURVE, "v2": []}, "refuse": {}}

    def send(method, url, *, token=None, form=None, body=None) -> bytes:
        query = parse_qs(urlparse(url).query)
        if url.startswith(google.ANALYTICS_URL) and query.get("dimensions") == [
            "elapsedVideoTimeRatio"
        ]:
            state["queries"].append(query)
            video = query["filters"][0].removeprefix("video==")
            if video in state["refuse"]:
                raise google.GoogleError(*state["refuse"][video])
            return json.dumps({"rows": state["curves"][video]}).encode()
        return fake_google(method, url, token=token, form=form, body=body)

    monkeypatch.setattr(google, "send", send)
    return state


def _sync(tmp_path, **kwargs) -> list[str]:
    conn = connect(database.URL)
    try:
        return retention.sync_all(conn, settings_for(tmp_path), **kwargs)
    finally:
        conn.close()


def _video_ids(tmp_path) -> dict[str, int]:
    return {r["platform_id"]: r["id"] for r in rows(tmp_path, "SELECT id, platform_id FROM videos")}


def test_biggest_drop_skips_both_ends():
    assert retention.biggest_drop(CURVE) == {"at": 0.51, "fall": 0.2}


def test_a_curve_that_never_falls_has_no_drop():
    assert retention.biggest_drop([[0.1, 0.5], [0.5, 0.5], [0.9, 0.6]]) is None


def test_sync_fetches_each_video_and_the_api_shows_the_curve(client, retention_google, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    assert _sync(tmp_path) == []
    queries = retention_google["queries"]
    assert sorted(q["filters"][0] for q in queries) == ["video==v1", "video==v2"]
    assert queries[0]["metrics"] == ["audienceWatchRatio,relativeRetentionPerformance"]
    assert queries[0]["startDate"] == ["2026-10-31"]  # a day early: Pacific time

    ids = _video_ids(tmp_path)
    response = client.get("/api/retention", params={"video_id": [ids["v1"], ids["v2"]]})
    body = response.json()["channels"][0]
    assert body["connected"] and body["enabled"] and body["synced_at"]
    curve = body["videos"][str(ids["v1"])]
    assert curve["points"][0] == [0.01, 1.0]
    assert curve["biggest_drop"] == {"at": 0.51, "fall": 0.2}
    assert curve["relative"] == 0.6
    assert body["videos"][str(ids["v2"])] is None  # fetched, but too few views yet


def test_an_empty_answer_keeps_the_stored_curve(client, retention_google, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    _sync(tmp_path)
    retention_google["curves"]["v1"] = []
    conn = connect(database.URL)
    with conn.transaction():
        conn.execute("UPDATE retention_curves SET fetched_at = '2000-01-01T00:00:00Z'")
    conn.close()
    _sync(tmp_path, force=True)
    ids = _video_ids(tmp_path)
    body = client.get("/api/retention", params={"video_id": ids["v1"]}).json()
    assert body["channels"][0]["videos"][str(ids["v1"])]["biggest_drop"]["at"] == 0.51


def test_sync_is_throttled_and_fresh_curves_are_not_fetched_again(
    client, retention_google, tmp_path
):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    _sync(tmp_path)
    retention_google["queries"].clear()
    _sync(tmp_path)
    _sync(tmp_path, force=True)
    assert retention_google["queries"] == []


def test_old_videos_are_fetched_again_after_a_week(client, retention_google, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    _sync(tmp_path)
    week_ago = (datetime.now(UTC) - timedelta(days=8)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn = connect(database.URL)
    with conn.transaction():
        conn.execute("UPDATE retention_curves SET fetched_at = %s", (week_ago,))
    conn.close()
    retention_google["queries"].clear()
    _sync(tmp_path, force=True)
    assert len(retention_google["queries"]) == 2


def test_a_refused_video_does_not_stop_the_others(client, retention_google, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    retention_google["refuse"]["v2"] = ("Google error 404: notFound", 404, "notFound")
    assert _sync(tmp_path) == []
    stored = {
        r[0]: r[1] for r in rows(tmp_path, "SELECT video_platform_id, points FROM retention_curves")
    }
    assert stored["v1"] and stored["v2"] is None


def test_studio_metrics_off_skips_the_channel(client, retention_google, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    client.patch(f"/api/channels/{channel}/features", json={"features": {"studio_metrics": False}})
    assert _sync(tmp_path) == []
    assert retention_google["queries"] == []
    ids = _video_ids(tmp_path)
    body = client.get("/api/retention", params={"video_id": ids["v1"]}).json()["channels"][0]
    assert body["enabled"] is False and body["videos"] == {}


def test_without_google_the_channel_says_so(client, tmp_path):
    seed(tmp_path)
    ids = _video_ids(tmp_path)
    body = client.get("/api/retention", params={"video_id": ids["v1"]}).json()["channels"][0]
    assert body["connected"] is False and body["videos"] == {}
    assert client.get("/api/retention").json() == {"channels": []}


def test_a_quota_error_stops_the_sync_and_is_shown(client, retention_google, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    for video in ("v1", "v2"):
        retention_google["refuse"][video] = ("Google error 403: quotaExceeded", 403, "quota")
    assert _sync(tmp_path) == ["Google error 403: quotaExceeded"]
    assert rows(tmp_path, "SELECT * FROM retention_curves") == []  # tried again next time
    ids = _video_ids(tmp_path)
    body = client.get("/api/retention", params={"video_id": ids["v1"]}).json()["channels"][0]
    assert body["error"] == "Google error 403: quotaExceeded"
