"""Instagram and TikTok beside YouTube: each network's own figures, never added together."""

from datetime import timedelta

import database
import pytest
from test_switch import NOW, add_channel, client_for, iso, turn

from viewflare.content.history import DAY, HOUR
from viewflare.core.db import connect


def add_network(
    conn,
    channel: int,
    platform: str,
    views: list[int],
    media_type: str = "reel",
    history_days: int = 40,
    **metrics,
) -> list[int]:
    """An account whose posts are 8, 9, 10... days old, the first one with `views[0]`. Every
    post had no figures `history_days` ago. `metrics` are the other figures of each post."""
    account = conn.execute(
        "INSERT INTO accounts (channel_id, platform, platform_id, handle) VALUES (%s, %s, "
        "%s, %s) RETURNING id",
        (channel, platform, f"{platform}-{channel}", "@studio"),
    ).fetchone()[0]
    now = int(NOW.timestamp())
    ids = []
    for n, count in enumerate(views):
        columns = {"views": count, **metrics}
        published = NOW - timedelta(days=8 + n)
        video = conn.execute(
            "INSERT INTO videos (account_id, platform_id, media_type, title, published_at, "
            f"synced_at, {', '.join(columns)}) "
            f"VALUES (%s, %s, %s, %s, %s, %s{', %s' * len(columns)}) RETURNING id",
            (
                account,
                f"{platform}-{channel}-{n}",
                media_type,
                f"{platform} post {n}",
                iso(published),
                iso(NOW),
                *columns.values(),
            ),
        ).fetchone()[0]
        ids.append(video)
        start = max(int(published.timestamp()) + HOUR, now - history_days * DAY)
        conn.executemany(
            f"INSERT INTO video_snapshots (video_id, taken_at, {', '.join(columns)}) "
            f"VALUES (%s, %s{', %s' * len(columns)})",
            [
                (video, start, *[0] * len(columns)),
                (video, now, *columns.values()),
            ],
        )
    return ids


@pytest.fixture
def app(tmp_path):
    with client_for(tmp_path) as client:
        conn = connect(database.URL)
        with conn.transaction():
            lore = add_channel(conn, "Lore")
        yield client, conn, lore
        conn.close()


def card(client, channel: int) -> dict:
    return client.get(f"/api/overview?channel_id={channel}").json()["channels"][0]


def listed(client, **query) -> dict:
    return client.get("/api/videos", params={"per_page": 100, **query}).json()


def offered(client, channel: int) -> list[str]:
    menu = client.get("/api/filter-channels").json()
    return next(item["networks"] for item in menu if item["id"] == channel)


def test_one_network_offers_no_choice_and_changes_nothing(app):
    client, _, lore = app

    assert offered(client, lore) == ["youtube"]
    assert card(client, lore)["networks"] == []
    found = listed(client)
    assert found["networks"] == ["youtube"]
    assert {v["platform"] for v in found["videos"]} == {"youtube"}
    assert listed(client, network="youtube")["videos"] == found["videos"]


def test_two_and_three_networks_keep_their_own_figures(app):
    client, conn, lore = app
    before = card(client, lore)
    youtube_videos = listed(client)["videos"]
    with conn.transaction():
        add_network(conn, lore, "instagram", [500, 300], likes=10, saves=4)

    assert offered(client, lore) == ["youtube", "instagram"]
    with conn.transaction():
        add_network(conn, lore, "tiktok", [7000], media_type="video", likes=20, shares=3)
    assert offered(client, lore) == ["youtube", "instagram", "tiktok"]

    after = card(client, lore)
    # The YouTube figures are exactly what they were.
    assert {k: v for k, v in after.items() if k != "networks"} == {
        k: v for k, v in before.items() if k != "networks"
    }
    instagram, tiktok = after["networks"]
    assert instagram["figures"] == {"views": 800, "likes": 20, "saves": 8}
    assert instagram["posts"] == 2 and not instagram["partial"]
    assert tiktok["figures"] == {"views": 7000, "likes": 20, "shares": 3}
    assert listed(client, network="youtube")["videos"] == youtube_videos


def test_a_metric_a_network_does_not_give_is_left_out_not_zero(app):
    client, conn, lore = app
    with conn.transaction():
        add_network(conn, lore, "instagram", [500])

    assert card(client, lore)["networks"][0]["figures"] == {"views": 500}
    video = listed(client, network="instagram")["videos"][0]
    assert video["likes"] is None and video["shares"] is None and video["saves"] is None
    assert video["url"] is None and video["is_short"] is False


def test_too_little_history_says_nothing(app):
    client, conn, lore = app
    with conn.transaction():
        ids = add_network(conn, lore, "instagram", [500, 300])
        conn.execute("DELETE FROM video_snapshots WHERE video_id = %s", (ids[0],))
        conn.execute("DELETE FROM video_snapshots WHERE video_id = %s", (ids[1],))

    summary = card(client, lore)["networks"][0]
    assert summary["figures"] == {"views": None}
    assert summary["daily_views"] == []


def test_a_history_starting_inside_the_period_is_partial(app):
    client, conn, lore = app
    with conn.transaction():
        add_network(conn, lore, "instagram", [500], history_days=3)
        conn.execute(
            "UPDATE videos SET published_at = %s WHERE media_type = 'reel'",
            (iso(NOW - timedelta(days=60)),),
        )

    summary = card(client, lore)["networks"][0]
    assert summary["partial"] and summary["figures"]["views"] == 500


def test_usual_is_per_network_and_format(app):
    client, conn, lore = app
    with conn.transaction():
        # Six reels and one carousel on Instagram; TikTok has far bigger numbers.
        add_network(conn, lore, "instagram", [1000, 100, 100, 100, 100, 100])
        add_network(conn, lore, "tiktok", [90000] * 6, media_type="video")
        conn.execute(
            "UPDATE videos SET media_type = 'carousel' WHERE platform_id = %s",
            (f"instagram-{lore}-5",),
        )

    words = {v["title"]: v["verdict"] for v in listed(client)["videos"]}
    # Four other reels: under the minimum of five, so no conclusion.
    assert words["instagram post 0"]["word"] == "Too early"
    assert words["instagram post 5"]["word"] == "Too early"
    assert words["tiktok post 0"]["word"] == "Normal"

    with conn.transaction():
        conn.execute("UPDATE videos SET media_type = 'reel' WHERE media_type = 'carousel'")
    words = {v["title"]: v["verdict"] for v in listed(client, network="instagram")["videos"]}
    assert words["instagram post 0"]["word"] == "Strong"
    assert words["instagram post 0"]["number"] == "10.0\u00d7 its usual views"


def test_networks_are_never_ranked_together(app):
    client, conn, lore = app
    with conn.transaction():
        add_network(conn, lore, "tiktok", [5, 90000], media_type="video")

    mixed = listed(client, sort="views")
    assert mixed["networks"] == ["tiktok", "youtube"]
    dates = [v["published_at"] for v in mixed["videos"]]
    assert dates == sorted(dates, reverse=True)

    alone = listed(client, sort="views", network="tiktok")
    assert [v["views"] for v in alone["videos"]] == [90000, 5]
    assert alone["videos"][0]["url"] == (f"https://www.tiktok.com/@studio/video/tiktok-{lore}-1")
    # Shorts and long are YouTube's formats.
    assert alone["chips"]["short"] == alone["chips"]["long"] == 0


def test_unknown_network_is_refused_by_the_api(app):
    client, _, _ = app

    assert client.get("/api/videos?network=myspace").status_code == 422


def test_an_off_or_archived_channel_stays_out(app):
    client, conn, lore = app
    with conn.transaction():
        add_network(conn, lore, "instagram", [500])

    turn(client, lore, False)
    assert client.get("/api/overview").json()["channels"] == []
    assert listed(client, network="instagram")["videos"][0]["verdict"] is None
    turn(client, lore, True)
    client.patch(f"/api/channels/{lore}", json={"archived": True})
    assert client.get("/api/filter-channels").json() == []
    assert listed(client, network="instagram")["videos"] == []


def test_a_channel_without_youtube(app):
    client, conn, _ = app
    with conn.transaction():
        reels = conn.execute(
            "INSERT INTO channels (name) VALUES ('Reels') RETURNING id"
        ).fetchone()[0]
        add_network(conn, reels, "instagram", [500], likes=1)

    found = card(client, reels)
    assert found["source"] is None and found["views"] is None
    assert found["networks"][0]["figures"]["views"] == 500
    assert offered(client, reels) == ["instagram"]
    assert listed(client, channel_id=reels)["total"] == 1
