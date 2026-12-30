"""Launch alert: a new video's first hours against the channel's usual launch."""

from datetime import UTC, datetime, timedelta

from test_discord import add_video, iso
from test_discord import channels as channels  # noqa: F401 (pytest fixture)
from test_overview import NOW, make_video

from viewflare.analytics import launches, overview
from viewflare.content.history import DAY, HOUR
from viewflare.core import features
from viewflare.jobs import discord


def launch(video_id: int, days_ago: float, at_12h: int, **values) -> overview.Video:
    """An earlier video tracked from its release, with `at_12h` views when 12 hours old."""
    age = int(days_ago * DAY)
    points = {age - HOUR: at_12h // 10, age - 12 * HOUR: at_12h, age - 24 * HOUR: at_12h * 2}
    return make_video(age, points, id=video_id, platform_id=f"p{video_id}", **values)


def new(views: int, **values) -> overview.Video:
    """The video being launched: 12 hours old, fresh numbers."""
    return make_video(
        12 * HOUR,
        {11 * HOUR: views // 10, 0: views},
        id=99,
        views=views,
        title="New one",
        platform_id="new",
        **values,
    )


def five_peers(at_12h: int = 100) -> list[overview.Video]:
    return [launch(i, 10 + i, at_12h) for i in range(1, 6)]


def test_clearly_above_usual():
    video = new(300)
    found = launches.judge(video, five_peers(), NOW)

    assert found == launches.Launch(99, True, 12 * HOUR, 300, 100, 5)
    words = launches.describe(found, video)
    assert words["kind"] == "launch_above"
    assert words["title"] == "“New one” is launching above your usual videos"
    assert words["detail"] == "300 views in its first 12 h · usually 100 at that age"
    assert words["action"] == {"label": "Open video", "href": "#/videos/99"}


def test_clearly_below_usual_suggests_title_and_thumbnail():
    video = new(20)
    found = launches.judge(video, five_peers(), NOW)

    assert found is not None and not found.above and found.usual == 100
    words = launches.describe(found, video)
    assert words["title"] == "“New one” is launching below your usual videos"
    assert words["action"] == {"label": "Open video", "href": "#/videos/99"}
    assert "title and thumbnail" in words["advice"]


def test_a_normal_launch_has_no_alert():
    assert launches.judge(new(80), five_peers(), NOW) is None
    assert launches.judge(new(150), five_peers(), NOW) is None


def test_under_five_videos_compares_with_the_previous_one_and_says_so():
    earlier = [launch(1, 20, 10), launch(2, 10, 100)]  # the previous video had 100
    video = new(30)
    found = launches.judge(video, earlier, NOW)

    assert found is not None and not found.above
    assert (found.usual, found.peers, found.from_previous) == (100, 1, True)
    assert launches.describe(found, video)["detail"] == (
        "30 views in its first 12 h · your previous video: 100 at that age · "
        "no average before 5 videos"
    )


def test_a_first_video_has_nothing_to_compare_with():
    assert launches.judge(new(5), [], NOW) is None
    # Older videos ViewFlare did not see launch do not count either.
    untracked = make_video(30 * DAY, {0: 5000}, id=1)
    assert launches.judge(new(5), [untracked], NOW) is None


def test_tiny_counts_are_not_an_alert():
    assert launches.judge(new(9), five_peers(3), NOW) is None


def test_shorts_are_compared_with_shorts_only():
    shorts = [launch(i, 10 + i, 1000, duration=30) for i in range(1, 6)]

    assert launches.judge(new(100), shorts, NOW) is None
    found = launches.judge(new(100, duration=30), shorts, NOW)
    assert found is not None and not found.above
    assert launches.describe(found, new(100, duration=30))["detail"].startswith("Short · ")


def test_after_a_day_the_first_24_hours_are_compared():
    video = make_video(30 * HOUR, {29 * HOUR: 1, 6 * HOUR: 600, 0: 700}, id=99, views=700)
    found = launches.judge(video, five_peers(), NOW)  # peers had 200 at 24 h

    assert found is not None and found.above
    assert (found.age, found.views, found.usual) == (DAY, 600, 200)


def test_too_young_stale_or_old_launches_wait():
    assert launches.judge(make_video(2 * HOUR, views=500, id=99), five_peers(), NOW) is None
    assert launches.judge(new(300, synced=NOW - 7 * HOUR), five_peers(), NOW) is None
    old = make_video(3 * DAY, {0: 5000}, id=99, views=5000)
    assert launches.judge(old, five_peers(), NOW) is None


def test_the_feature_can_be_off_per_channel():
    videos = [*five_peers(), new(300)]

    assert set(launches.find(videos, NOW)) == {99}
    assert launches.find(videos, NOW, off={1}) == {}


def test_today_puts_a_launch_below_usual_first_instead_of_the_plain_launch_line():
    videos = [*five_peers(), new(20), make_video(5 * DAY, id=50, rising=True, views_24h=90)]
    alerts = launches.find(videos, NOW)
    today = overview._today(
        videos, [], {1: "Lore"}, {"enabled": True, "last_run": None}, NOW, alerts=alerts
    )

    assert [item["kind"] for item in today] == ["launch_below", "rising"]
    assert today[0]["channel"] == "Lore"


def test_the_discord_summary_tells_about_a_launch(channels):  # noqa: F811
    conn, lore, _ = channels
    moment = datetime.now(UTC).replace(microsecond=0)
    now = int(moment.timestamp())
    for index in range(2):
        published = now - (10 + index) * DAY
        add_video(conn, lore, f"old{index}", f"Old {index}", None)
        video_id = conn.execute("SELECT max(id) FROM videos").fetchone()[0]
        with conn.transaction():
            conn.execute(
                "UPDATE videos SET published_at = %s, duration_seconds = 600 WHERE id = %s",
                (iso(datetime.fromtimestamp(published, UTC)), video_id),
            )
            conn.executemany(
                "INSERT INTO video_snapshots (video_id, taken_at, views) VALUES (%s, %s, %s)",
                [(video_id, published + HOUR, 5), (video_id, published + 12 * HOUR, 100)],
            )
    add_video(conn, lore, "fresh", "Fresh one", 20, synced=moment)
    with conn.transaction():
        conn.execute(
            "UPDATE videos SET published_at = %s, duration_seconds = 600, views = 20 "
            "WHERE platform_id = 'fresh'",
            (iso(moment - timedelta(hours=12)),),
        )

    text = discord.preview(conn, moment)["text"]
    assert (
        "⚠️ Fresh one: launching below your usual videos. 20 views in its first 12 h · your "
        "previous video: 100 at that age · no average before 5 videos. Check the title and "
        "thumbnail now, while it is early. <https://www.youtube.com/watch?v=fresh>"
    ) in text
    assert "+20 views in 24 h" not in text  # said once, not again as a growing video

    features.set_enabled(conn, lore, {launches.FEATURE: False})
    assert "launching below" not in discord.preview(conn, moment)["text"]
