from datetime import UTC, datetime, timedelta

import database
import test_studio

from viewflare.analytics import channel_analytics
from viewflare.content import history
from viewflare.platforms import google

# The Studio tests' fake Google and app, shared as fixtures.
client = test_studio.client
fake_google = test_studio.fake_google

YESTERDAY = datetime.now(UTC).date() - timedelta(days=1)


def _day(back: int) -> str:
    return (YESTERDAY - timedelta(days=back)).isoformat()


def _sync(tmp_path, **kwargs) -> list[str]:
    conn = database.connect()
    try:
        return channel_analytics.sync_all(conn, test_studio.settings_for(tmp_path), **kwargs)
    finally:
        conn.close()


def _connected(client, tmp_path) -> int:
    channel, _ = test_studio.seed(tmp_path)
    test_studio.sign_in(client, channel)
    return channel


def _days(tmp_path) -> list[dict]:
    found = test_studio.rows(tmp_path, "SELECT * FROM channel_analytics_days ORDER BY day, format")
    return [dict(row) for row in found]


def _formats(tmp_path) -> dict[str, str | None]:
    found = test_studio.rows(tmp_path, "SELECT platform_id, format FROM videos")
    return {row["platform_id"]: row["format"] for row in found}


def _set(tmp_path, sql: str, *values) -> None:
    conn = database.connect()
    with conn.transaction():
        conn.execute(sql, values)
    conn.close()


def _asked_days(fake_google) -> list[tuple[str, str]]:
    return [
        (query["startDate"][0], query["endDate"][0])
        for query in fake_google.report_queries
        if query["dimensions"] == ["day,creatorContentType"]
    ]


def test_first_sync_backfills_ninety_days_split_by_format(client, fake_google, tmp_path):
    _connected(client, tmp_path)
    fake_google.day_rows = [
        [_day(1), "shorts", 500, 200, 90, 66.5, 4, 1, 7],
        [_day(1), "videoOnDemand", 100, 80, 250, 30.0, 2, 0, 1],
        [_day(1), "LIVE_STREAM", 10, 9, 40, 12.0, 0, 0, 0],
        [_day(3), "creatorContentTypeUnspecified", 0, 0, 0, 0, 1, 0, 0],
    ]
    errors = _sync(tmp_path)
    assert errors == []
    assert _asked_days(fake_google) == [(_day(89), _day(0))]
    days = _days(tmp_path)
    assert [row["format"] for row in days] == ["other", "live", "short", "video"]
    assert days[2] == {
        "user_id": database.OWNER,
        "account_id": days[2]["account_id"],
        "day": _day(1),
        "format": "short",
        "views": 500,
        "engaged_views": 200,
        "watch_minutes": 90.0,
        "avg_view_percentage": 66.5,
        "subscribers_gained": 4,
        "subscribers_lost": 1,
        "shares": 7,
    }
    assert _formats(tmp_path) == {"v1": "short", "v2": "video"}


def test_later_syncs_read_recent_days_again_and_replace_them(client, fake_google, tmp_path):
    _connected(client, tmp_path)
    fake_google.day_rows = [
        [_day(20), "shorts", 5, 5, 1, 50.0, 0, 0, 0],
        [_day(2), "shorts", 10, 8, 2, 50.0, 0, 0, 0],
    ]
    _sync(tmp_path)
    fake_google.report_queries.clear()
    _sync(tmp_path)
    assert fake_google.report_queries == []  # synced less than SYNC_EVERY ago

    fake_google.day_rows = [[_day(2), "videoOnDemand", 12, 9, 3, 40.0, 1, 0, 0]]  # revised
    _sync(tmp_path, force=True)
    assert _asked_days(fake_google) == [(_day(channel_analytics.REFRESH_DAYS), _day(0))]
    assert [(r["day"], r["format"], r["views"]) for r in _days(tmp_path)] == [
        (_day(20), "short", 5),
        (_day(2), "video", 12),
    ]
    # Both formats are known: they are not asked again.
    assert all(q["dimensions"] != ["video,creatorContentType"] for q in fake_google.report_queries)


def test_an_empty_answer_keeps_the_stored_days(client, fake_google, tmp_path):
    _connected(client, tmp_path)
    fake_google.day_rows = [[_day(2), "shorts", 10, 8, 2, 50.0, 0, 0, 0]]
    _sync(tmp_path)
    fake_google.day_rows = []
    _sync(tmp_path, force=True)
    assert len(_days(tmp_path)) == 1


def test_the_backfill_is_asked_again_until_google_answers(client, fake_google, tmp_path):
    _connected(client, tmp_path)
    _sync(tmp_path)  # nothing yet
    fake_google.report_queries.clear()
    _sync(tmp_path, force=True)
    assert _asked_days(fake_google) == [(_day(89), _day(0))]


def test_a_missing_figure_is_stored_as_missing(client, fake_google, tmp_path):
    _connected(client, tmp_path)
    test_studio.worker_tick(tmp_path)
    fake_google.day_rows = [
        [_day(2), "shorts", 10, None, None, 50.0, None, 0, 0],
        [_day(1), "shorts", 0, 0, 0, 0, 1, 0, 0],  # no view: no percentage viewed
    ]
    _sync(tmp_path)
    first, second = _days(tmp_path)
    assert (first["engaged_views"], first["watch_minutes"], first["subscribers_gained"]) == (
        None,
        None,
        None,
    )
    assert second["avg_view_percentage"] is None
    assert second["subscribers_gained"] == 1
    percentages = test_studio.rows(
        tmp_path,
        "SELECT s.avg_view_percentage FROM video_studio_stats s "
        "JOIN videos v ON v.id = s.video_id ORDER BY v.platform_id",
    )
    assert [row[0] for row in percentages] == [61.5, None]


def test_length_decides_only_while_youtube_says_nothing(client, fake_google, tmp_path):
    _connected(client, tmp_path)
    _set(tmp_path, "UPDATE videos SET duration_seconds = 60")
    fake_google.format_rows = [["v1", "videoOnDemand", 5], ["v2", "somethingNew", 5]]
    _sync(tmp_path)
    assert _formats(tmp_path) == {"v1": "video", "v2": None}

    def listed(kind: str) -> list[str]:
        body = client.get(f"/api/videos?show={kind}").json()
        return [video["platform_id"] for video in body["videos"]]

    assert listed("short") == ["v2"]  # a minute long, and YouTube said nothing known
    assert listed("long") == ["v1"]  # a minute long, but not a Short
    assert history.is_short("short", None) is True
    assert history.is_short("live", 30) is False
    assert history.is_short(None, 181) is False
    assert history.is_short(None, None) is None


def test_without_google_nothing_is_asked(client, fake_google, tmp_path):
    test_studio.seed(tmp_path)
    errors = _sync(tmp_path, force=True)
    assert errors == []
    assert fake_google.report_queries == []


def test_a_channel_with_studio_metrics_off_is_never_called(client, fake_google, tmp_path):
    channel = _connected(client, tmp_path)
    client.patch(f"/api/channels/{channel}/features", json={"features": {"studio_metrics": False}})
    fake_google.report_queries.clear()
    errors = _sync(tmp_path, force=True)
    assert errors == []
    assert fake_google.report_queries == []


def test_a_failing_call_is_kept_and_the_backfill_tried_again(
    client, fake_google, tmp_path, monkeypatch
):
    _connected(client, tmp_path)
    _set(tmp_path, "DELETE FROM channel_analytics_syncs")

    def broken(*args, **kwargs):
        raise google.GoogleError("Can't reach Google (URLError).")

    with monkeypatch.context() as patch:
        patch.setattr(google, "send", broken)
        errors = _sync(tmp_path, force=True)
        assert errors == ["Can't reach Google (URLError)."]
    fake_google.report_queries.clear()
    errors = _sync(tmp_path)
    assert errors == []
    assert _asked_days(fake_google) == [(_day(89), _day(0))]


def test_disconnecting_google_deletes_the_figures_and_formats(client, fake_google, tmp_path):
    channel = _connected(client, tmp_path)
    fake_google.day_rows = [[_day(1), "shorts", 1, 1, 1, 1.0, 0, 0, 0]]
    _sync(tmp_path)
    response = client.delete(f"/api/channels/{channel}/google")
    assert response.status_code < 300
    assert _days(tmp_path) == []
    assert set(_formats(tmp_path).values()) == {None}
