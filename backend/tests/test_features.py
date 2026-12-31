import database
import pytest
from test_videos import LORE, RAID, add_channel, fake_youtube, make_client  # noqa: F401

from viewflare.core import features
from viewflare.core.db import init_db
from viewflare.jobs import scheduler


def count_snapshots(path) -> int:
    conn = database.connect()
    try:
        return conn.execute("SELECT count(*) FROM video_snapshots").fetchone()[0]
    finally:
        conn.close()


def test_a_channel_without_any_choice_has_every_feature_on(tmp_path):
    path = database.URL
    init_db(path)
    with database.connect() as old:
        old.execute("INSERT INTO channels (name) VALUES ('Lore')")

    conn = database.connect()
    assert conn.execute("SELECT count(*) FROM channel_features").fetchone()[0] == 0
    channel_id = conn.execute("SELECT id FROM channels").fetchone()[0]
    assert features.enabled_for(conn, channel_id) == {
        "video_stats": True,
        "stats_history": True,
        "launch_alert": True,
        "publishing_time": True,
        "studio_metrics": True,
        "money": True,
        "traffic_sources": True,
        "comments_to_answer": True,
        "unread_emails": True,
        "discord_summary": True,
        "search_terms": True,
        "insights_reach": True,
        "insights_clicks": True,
        "insights_watch": True,
        "insights_best": True,
        "release_calendar": True,
        "change_log": True,
    }
    conn.close()


def test_features_are_deleted_with_their_channel(tmp_path):
    init_db(database.URL)
    conn = database.connect()
    with conn.transaction():
        conn.execute("INSERT INTO channels (id, name) VALUES (1, 'Lore')")
        features.set_enabled(conn, 1, {"video_stats": False})
        conn.execute("DELETE FROM channels WHERE id = 1")
    assert conn.execute("SELECT count(*) FROM channel_features").fetchone()[0] == 0
    conn.close()


def test_registry_lists_every_feature(tmp_path):
    with make_client(tmp_path) as client:
        body = client.get("/api/features").json()
    assert [f["key"] for f in body] == list(features.REGISTRY)
    assert all(f["label"] and f["description"] for f in body)


def test_everything_is_on_by_default(tmp_path):
    with make_client(tmp_path) as client:
        channel_id = add_channel(tmp_path, "Lore", LORE)
        state = client.get(f"/api/channels/{channel_id}/features").json()
        listed = client.get("/api/channels").json()
    assert state == {
        "video_stats": True,
        "stats_history": True,
        "launch_alert": True,
        "publishing_time": True,
        "studio_metrics": True,
        "money": True,
        "traffic_sources": True,
        "comments_to_answer": True,
        "unread_emails": True,
        "discord_summary": True,
        "search_terms": True,
        "insights_reach": True,
        "insights_clicks": True,
        "insights_watch": True,
        "insights_best": True,
        "release_calendar": True,
        "change_log": True,
    }
    assert listed[0]["features"] == state


def test_switch_a_feature_off_and_on(tmp_path):
    with make_client(tmp_path) as client:
        lore = add_channel(tmp_path, "Lore", LORE)
        raid = add_channel(tmp_path, "Raid", RAID)
        off = client.patch(
            f"/api/channels/{lore}/features", json={"features": {"video_stats": False}}
        )
        assert off.json() == {
            "video_stats": False,
            "stats_history": True,
            "launch_alert": True,
            "publishing_time": True,
            "studio_metrics": True,
            "money": True,
            "traffic_sources": True,
            "comments_to_answer": True,
            "unread_emails": True,
            "discord_summary": True,
            "search_terms": True,
            "insights_reach": True,
            "insights_clicks": True,
            "insights_watch": True,
            "insights_best": True,
            "release_calendar": True,
            "change_log": True,
        }
        assert client.get(f"/api/channels/{raid}/features").json()["video_stats"] is True
        assert client.get("/api/channels").json()[0]["features"]["video_stats"] is False
        on = client.patch(
            f"/api/channels/{lore}/features", json={"features": {"video_stats": True}}
        )
        assert on.json() == {
            "video_stats": True,
            "stats_history": True,
            "launch_alert": True,
            "publishing_time": True,
            "studio_metrics": True,
            "money": True,
            "traffic_sources": True,
            "comments_to_answer": True,
            "unread_emails": True,
            "discord_summary": True,
            "search_terms": True,
            "insights_reach": True,
            "insights_clicks": True,
            "insights_watch": True,
            "insights_best": True,
            "release_calendar": True,
            "change_log": True,
        }


def test_switches_survive_a_rename(tmp_path):
    with make_client(tmp_path) as client:
        lore = add_channel(tmp_path, "Lore", LORE)
        client.patch(f"/api/channels/{lore}/features", json={"features": {"stats_history": False}})
        client.patch(f"/api/channels/{lore}", json={"name": "Lore 2"})
        assert client.get(f"/api/channels/{lore}/features").json()["stats_history"] is False


def test_unknown_feature_and_unknown_channel_are_refused(tmp_path):
    with make_client(tmp_path) as client:
        lore = add_channel(tmp_path, "Lore", LORE)
        bad = client.patch(f"/api/channels/{lore}/features", json={"features": {"nope": True}})
        missing = client.patch(
            "/api/channels/999/features", json={"features": {"video_stats": False}}
        )
        missing_get = client.get("/api/channels/999/features")
    assert bad.status_code == 422
    assert bad.json()["detail"]["field"] == "features"
    assert missing.status_code == 404
    assert missing_get.status_code == 404


def test_video_stats_off_makes_no_api_call_for_that_channel(tmp_path, fake_youtube):  # noqa: F811
    with make_client(tmp_path) as client:
        lore = add_channel(tmp_path, "Lore", LORE)
        add_channel(tmp_path, "Raid", RAID)
        client.patch(f"/api/channels/{lore}/features", json={"features": {"video_stats": False}})
        before = client.get("/api/videos").json()["quota"]["used"]
        body = client.post("/api/videos/refresh").json()

    assert {v["channel_name"] for v in body["videos"]} == {"Raid"}
    # Only the Raid channel was asked for: 3 calls (channel, playlist, stats), 3 units.
    assert fake_youtube.calls == ["channels", "playlistItems", "videos"]
    assert body["quota"]["used"] - before == 3


def test_all_channels_off_means_no_call_at_all(tmp_path, fake_youtube):  # noqa: F811
    with make_client(tmp_path) as client:
        lore = add_channel(tmp_path, "Lore", LORE)
        client.patch(f"/api/channels/{lore}/features", json={"features": {"video_stats": False}})
        conn = database.connect()
        assert scheduler.run_once(conn, "test-key") is True
        conn.close()
        assert client.get("/api/videos").json()["quota"]["used"] == 0
    assert fake_youtube.calls == []


def test_a_disabled_channel_is_left_out_of_the_refresh_cost(tmp_path):
    with make_client(tmp_path) as client:
        lore = add_channel(tmp_path, "Lore", LORE)
        add_channel(tmp_path, "Raid", RAID)
        conn = database.connect()
        from viewflare.content import videos

        # The two channels in one call, an uploads page each, their recent videos together.
        assert videos.refresh_cost(conn) == (4, 0)
        client.patch(f"/api/channels/{lore}/features", json={"features": {"video_stats": False}})
        assert videos.refresh_cost(conn) == (3, 0)
        conn.close()


def test_stats_history_off_keeps_the_videos_but_stores_no_snapshot(tmp_path, fake_youtube):  # noqa: F811
    with make_client(tmp_path) as client:
        lore = add_channel(tmp_path, "Lore", LORE)
        add_channel(tmp_path, "Raid", RAID)
        client.patch(f"/api/channels/{lore}/features", json={"features": {"stats_history": False}})
        body = client.post("/api/videos/refresh").json()

    assert {v["channel_name"] for v in body["videos"]} == {"Lore", "Raid"}
    conn = database.connect()
    names = [
        row["name"]
        for row in conn.execute(
            "SELECT DISTINCT channels.name FROM video_snapshots "
            "JOIN videos ON videos.id = video_snapshots.video_id "
            "JOIN accounts ON accounts.id = videos.account_id "
            "JOIN channels ON channels.id = accounts.channel_id"
        )
    ]
    conn.close()
    assert names == ["Raid"]


@pytest.mark.parametrize("key", list(features.REGISTRY))
def test_unknown_keys_fail_loudly_in_helpers(tmp_path, key):
    init_db(database.URL)
    conn = database.connect()
    assert features.disabled_channels(conn, key) == set()
    with pytest.raises(KeyError):
        features.disabled_channels(conn, "nope")
    with pytest.raises(KeyError), conn:
        features.set_enabled(conn, 1, {"nope": True})
    conn.close()
