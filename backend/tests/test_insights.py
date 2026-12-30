from datetime import datetime, timedelta

import database
from test_overview import NOW, iso, make_video
from test_videos import LORE, RAID, add_channel, make_client

from viewflare.analytics import insights
from viewflare.content.history import DAY
from viewflare.content.videos import QUOTA_TIMEZONE
from viewflare.core import features
from viewflare.core.db import connect


def _seed(conn, channel_id):
    account = conn.execute(
        "SELECT id FROM accounts WHERE channel_id = %s", (channel_id,)
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO google_connections (account_id, refresh_token, scope) VALUES (%s, %s, %s)",
        (account, "fixture", "read-only"),
    )
    today = datetime.fromtimestamp(NOW, QUOTA_TIMEZONE).date()
    days = [(today - timedelta(days=offset)).strftime("%Y%m%d") for offset in (4, 3, 2)]
    for label, amount, click_rate, watched, score in (
        ("Hidden", 4, 0.10, 300, None),
        ("Unclicked", 50, 0.02, 300, None),
        ("Unwatched", 50, 0.10, 150, None),
        ("Best", 50, 0.10, 300, 2.4),
        ("Runner up", 50, 0.10, 300, 1.8),
        ("Typical", 50, 0.10, 300, 1.0),
        ("Usual", 50, 0.10, 300, 1.0),
    ):
        video = conn.execute(
            "INSERT INTO videos (account_id, platform_id, title, published_at, views, "
            "synced_at, duration_seconds, score) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
            "RETURNING id",
            (
                account,
                label.replace(" ", "_"),
                label,
                iso(NOW - 5 * DAY),
                200,
                iso(NOW),
                600,
                score,
            ),
        ).fetchone()[0]
        conn.executemany(
            "INSERT INTO video_reach_days VALUES (%s, %s, %s, %s, %s)",
            [(account, label.replace(" ", "_"), day, amount, amount * click_rate) for day in days],
        )
        conn.execute(
            "INSERT INTO video_studio_stats (video_id, avg_view_seconds, updated_at) "
            "VALUES (%s, %s, %s)",
            (video, watched, iso(NOW)),
        )
        conn.execute(
            "INSERT INTO video_snapshots (video_id, taken_at, views) VALUES (%s, %s, %s)",
            (video, NOW, 200),
        )
    return account


def test_insights_shows_actions_then_best_and_honors_each_switch(tmp_path):
    with make_client(tmp_path) as client:
        channel = add_channel(tmp_path, "Lore", LORE)
        add_channel(tmp_path, "Archived", RAID, archived=True)
        with connect(database.URL) as conn:
            _seed(conn, channel)
        response = client.get("/api/insights")
        assert response.status_code == 200
        (card,) = response.json()["channels"]
        assert (card["name"], card["state"], card["studio_state"]) == ("Lore", "watch", "ready")
        reach, clicks, best = card["findings"]
        assert (reach["kind"], reach["value"], reach["typical"]) == ("reach", 12, 150)
        assert (clicks["kind"], clicks["value"], clicks["typical"]) == ("clicks", 0.02, 0.1)
        assert best["common"] == "Videos of 8 to 15 minutes"
        assert [video["score"] for video in best["videos"]] == [2.4, 1.8]

        with connect(database.URL) as conn:
            conn.execute("UPDATE videos SET synced_at = %s WHERE title = 'Best'", (iso(NOW + 1),))
            (card,) = insights.build(conn, NOW + 1)
            assert [video["title"] for video in card["findings"][-1]["videos"]] == ["Runner up"]

        with connect(database.URL) as conn:
            features.set_enabled(conn, channel, {insights.REACH: False, insights.BEST: False})
        (card,) = client.get("/api/insights").json()["channels"]
        assert [finding["kind"] for finding in card["findings"]] == ["clicks", "watch"]

        with connect(database.URL) as conn:
            features.set_enabled(conn, channel, {"studio_metrics": False})
        (card,) = client.get("/api/insights").json()["channels"]
        assert (card["studio_state"], card["findings"]) == ("studio_off", [])


def test_gaps_and_reconnect_stay_unknown(tmp_path):
    with make_client(tmp_path):
        channel = add_channel(tmp_path, "Lore", LORE)
        with connect(database.URL) as conn:
            account = _seed(conn, channel)
            conn.execute(
                "DELETE FROM video_reach_days WHERE video_platform_id = 'Hidden' AND day = "
                "(SELECT min(day) FROM video_reach_days)"
            )
            (card,) = insights.build(conn, NOW)
            assert "Hidden" not in [finding.get("title") for finding in card["findings"]]
            conn.execute(
                "UPDATE google_connections SET needs_reconnect = true WHERE account_id = %s",
                (account,),
            )
            (card,) = insights.build(conn, NOW)
            assert (card["state"], card["studio_state"], card["findings"]) == (
                "early",
                "connect",
                [],
            )


def test_diagnosis_keeps_only_first_weaker_step_and_compares_its_own_peers():
    videos = [make_video(5 * DAY, id=i) for i in range(1, 7)]
    videos += [make_video(5 * DAY, id=7, duration=60), make_video(5 * DAY, id=8, account_id=2)]
    metrics = {video.id: insights.Metrics(300, 0.09, 0.4) for video in videos}
    metrics[1] = insights.Metrics(10, None, 0.02)
    enabled = dict.fromkeys(insights.DIAGNOSTICS, True)
    [(_, finding)] = insights._diagnoses(videos, metrics, enabled, NOW)
    assert (finding["kind"], finding["peers"]) == ("reach", 5)
    assert insights._diagnoses(videos[:5], metrics, enabled, NOW) == []


def test_a_short_gets_no_finding_about_its_click_rate():
    videos = [make_video(5 * DAY, id=i, duration=60) for i in range(1, 7)]
    metrics = {video.id: insights.Metrics(300, 0.09, 0.4) for video in videos}
    metrics[1] = insights.Metrics(300, 0.01, 0.4)
    enabled = dict.fromkeys(insights.DIAGNOSTICS, True)

    assert insights._diagnoses(videos, metrics, enabled, NOW) == []
