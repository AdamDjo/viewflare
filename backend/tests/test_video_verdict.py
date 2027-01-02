from dataclasses import replace
from datetime import UTC, datetime, timedelta

import database
import pytest
from fastapi.testclient import TestClient

from viewflare.analytics import video_verdict as verdict
from viewflare.app import create_app
from viewflare.content.history import DAY, HOUR
from viewflare.core.config import Settings
from viewflare.core.db import connect

LONG = verdict.Video(
    id=1,
    channel_id=1,
    short=False,
    age=30 * DAY,
    views=1000,
    rising=False,
    score=1.0,
    ctr=0.05,
    impressions=1000,
    watched=50.0,
)


def peers(**figures) -> list[verdict.Video]:
    return [replace(LONG, id=number, **figures) for number in range(2, 7)]


@pytest.mark.parametrize(
    ("figures", "word"),
    [
        ({"rising": True, "score": 0.1}, verdict.RISING),
        ({"age": 5 * HOUR, "score": 0.1}, verdict.TOO_EARLY),
        ({"short": None}, verdict.TOO_EARLY),
        ({"ctr": 0.034}, verdict.FEW_CLICKS),
        ({"ctr": 0.035}, verdict.NORMAL),
        ({"ctr": 0.01, "impressions": 99}, verdict.NORMAL),
        ({"watched": 37.0}, verdict.LOW_WATCH),
        ({"watched": 37.5}, verdict.NORMAL),
        ({"watched": 1.0, "views": 49}, verdict.NORMAL),
        ({"score": 0.6}, verdict.SLOW),
        ({"score": 1.5}, verdict.STRONG),
        ({"score": 1.49}, verdict.NORMAL),
    ],
)
def test_each_rule(figures, word):
    assert verdict.of(replace(LONG, **figures), peers()).word == word


def test_only_the_words_about_a_weakness_need_a_look():
    words = (
        verdict.RISING,
        verdict.FEW_CLICKS,
        verdict.LOW_WATCH,
        verdict.SLOW,
        verdict.STRONG,
        verdict.NORMAL,
        verdict.TOO_EARLY,
    )
    looked = {word for word in words if verdict.Verdict(word, "").needs_look}
    assert looked == {verdict.FEW_CLICKS, verdict.LOW_WATCH, verdict.SLOW}


def test_without_a_score_a_settled_video_compares_its_total_views():
    old = replace(LONG, score=None)
    assert verdict.of(replace(old, views=600), peers(score=None)).word == verdict.SLOW
    assert verdict.of(replace(old, views=1500), peers(score=None)).word == verdict.STRONG
    # A week is not over: its total still grows.
    young = replace(old, age=6 * DAY, views=600)
    assert verdict.of(young, peers(score=None)).word == verdict.TOO_EARLY
    assert verdict.of(old, peers(score=None, age=6 * DAY)).word == verdict.TOO_EARLY


def test_too_few_videos_of_the_format_to_compare_with():
    alone = replace(LONG, score=None, ctr=0.001, watched=1.0)
    found = verdict.of(alone, [alone, *peers()[:4]])
    assert found.word == verdict.TOO_EARLY
    assert "videos" in found.reason


def test_missing_figures_are_left_out_of_the_comparison():
    bare = replace(LONG, ctr=None, impressions=None, watched=None, views=None, score=None)
    assert verdict.of(bare, peers()).word == verdict.TOO_EARLY
    assert verdict.of(replace(LONG, score=None), peers(views=None)).word == verdict.TOO_EARLY


def test_a_short_is_not_judged_on_its_click_rate():
    short = replace(LONG, short=True, ctr=0.001)
    found = verdict.of(short, peers(short=True))
    assert found.word == verdict.NORMAL
    assert "Shorts" in found.reason


def iso(age: timedelta) -> str:
    return (datetime.now(UTC) - age).strftime("%Y-%m-%dT%H:%M:%SZ")


def add_video(conn, account: int, name: str, *, seconds: int, views: int) -> None:
    conn.execute(
        "INSERT INTO videos (account_id, platform_id, title, published_at, duration_seconds, "
        "views, synced_at) VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (account, name, name, iso(timedelta(days=20)), seconds, views, iso(timedelta())),
    )


@pytest.fixture
def client(tmp_path):
    """A channel with six long videos, one of them slow, and six Shorts, one rising."""
    path = database.URL
    with TestClient(
        create_app(Settings(database_url=path, data_dir=tmp_path)), base_url="http://localhost"
    ) as client:
        conn = connect(path)
        with conn.transaction():
            channel = conn.execute(
                "INSERT INTO channels (name) VALUES ('Lore') RETURNING id"
            ).fetchone()[0]
            account = conn.execute(
                "INSERT INTO accounts (channel_id, platform, platform_id) "
                "VALUES (%s, 'youtube', 'UC1') RETURNING id",
                (channel,),
            ).fetchone()[0]
            for name, views in (*((f"long{n}", 1000) for n in range(1, 6)), ("slow", 100)):
                add_video(conn, account, name, seconds=600, views=views)
            # The Shorts have far fewer views than the long videos: they are not slow for it.
            for name in ("short1", "short2", "short3", "short4", "short5", "rising"):
                add_video(conn, account, name, seconds=30, views=200)
            conn.execute("UPDATE videos SET rising = true WHERE platform_id = 'rising'")
            conn.execute(
                "INSERT INTO video_studio_stats (video_id, ctr, impressions, "
                "avg_view_percentage, updated_at) "
                "SELECT id, 0.04, 500, 61.5, synced_at FROM videos "
                "WHERE platform_id = 'long1'"
            )
        conn.close()
        yield client


def listed(client, query: str = "") -> dict:
    return client.get(f"/api/videos?{query}").json()


def test_videos_are_compared_within_their_format(client):
    words = {video["title"]: video["verdict"]["word"] for video in listed(client)["videos"]}
    assert words["slow"] == verdict.SLOW
    assert words["short1"] == verdict.NORMAL
    assert words["rising"] == verdict.RISING


@pytest.mark.parametrize("chip", ["look", "rising", "short", "long"])
def test_a_chip_shows_as_many_videos_as_it_counts(client, chip):
    counts = listed(client)["chips"]
    assert counts == {"look": 1, "rising": 1, "short": 6, "long": 6}
    shown = listed(client, f"show={chip}")
    assert shown["total"] == len(shown["videos"]) == counts[chip]
    # The counts do not move with the chip pressed.
    assert shown["chips"] == counts


def test_chips_follow_the_search_the_period_and_the_channel(client):
    assert listed(client, "q=short")["chips"] == {"look": 0, "rising": 0, "short": 5, "long": 0}
    assert set(listed(client, "period=7d")["chips"].values()) == {0}
    assert set(listed(client, "channel_id=99")["chips"].values()) == {0}


def test_the_table_gets_the_share_watched_and_sorts_on_it(client):
    first = listed(client, "sort=watched")["videos"][0]
    assert first["title"] == "long1"
    assert first["studio"]["avg_view_percentage"] == 61.5
    assert listed(client, "sort=ctr")["videos"][0]["title"] == "long1"


def test_reach_of_one_video_by_source(client, tmp_path):
    video = listed(client, "q=long1")["videos"][0]["id"]
    assert client.get(f"/api/videos/{video}/reach").json()["long"]["sources"] == []
    conn = connect(database.URL)
    with conn.transaction():
        conn.execute(
            "INSERT INTO google_connections (account_id, refresh_token, scope) VALUES (1, 'x', 'x')"
        )
        conn.execute(
            "INSERT INTO video_reach_source_days (account_id, video_platform_id, day, source, "
            "impressions, clicks) VALUES (1, 'long1', '20261201', '3', 200, 10)"
        )
    conn.close()
    found = client.get(f"/api/videos/{video}/reach").json()
    assert found["long"]["ctr"] == pytest.approx(0.05)
    assert found["long"]["sources"][0]["impressions"] == 200


def test_comments_and_changes_of_one_video(client, tmp_path):
    videos = {v["title"]: v["id"] for v in listed(client)["videos"]}
    conn = connect(database.URL)
    with conn.transaction():
        for name in ("long1", "slow"):
            conn.execute(
                "INSERT INTO comments_to_answer (account_id, comment_id, video_platform_id, "
                "author, text, published_at, likes, is_question) "
                "VALUES (1, %s, %s, 'Ann', 'How?', %s, 0, true)",
                (f"c-{name}", name, iso(timedelta(days=1))),
            )
            conn.execute(
                "INSERT INTO video_changes (video_id, field, old_value, new_value, "
                "detected_at) VALUES (%s, 'title', 'a', 'b', %s)",
                (videos[name], iso(timedelta(days=1))),
            )
    conn.close()
    comments = client.get(f"/api/comments?video_id={videos['slow']}").json()["channels"][0]
    assert comments["total"] == 1
    assert [c["video_id"] for c in comments["comments"]] == [videos["slow"]]
    assert client.get("/api/comments").json()["channels"][0]["total"] == 2
    changed = client.get(f"/api/changes?video_id={videos['slow']}").json()["channels"][0]
    assert [c["video_id"] for c in changed["changes"]] == [videos["slow"]]
    # A video without a change still lists its channel: only a log turned off leaves it out.
    quiet = client.get(f"/api/changes?video_id={videos['long2']}").json()["channels"]
    assert [c["changes"] for c in quiet] == [[]]
    assert client.get("/api/changes").json()["channels"][0]["changes"]


@pytest.mark.parametrize(
    ("figures", "number", "step"),
    [
        ({"ctr": 0.025}, "2.5% CTR, usually 5.0%", "Try a new title or thumbnail."),
        (
            {"watched": 25.0},
            "25% watched, usually 50%",
            "Find where viewers leave, and tighten that part next time.",
        ),
        ({"score": 0.4}, "0.4\u00d7 its usual views", None),
        ({"score": 2.0}, "2.0\u00d7 its usual views", None),
        ({"rising": True}, None, None),
        ({"age": HOUR}, None, None),
    ],
)
def test_a_verdict_carries_its_number_and_an_honest_next_step(figures, number, step):
    found = verdict.of(replace(LONG, **figures), peers())
    assert (found.number, found.step) == (number, step)


@pytest.mark.parametrize("order", ["desc", "asc"])
def test_sorting_on_new_subscribers_puts_unknown_last(client, tmp_path, order):
    conn = connect(database.URL)
    with conn.transaction():
        conn.execute("UPDATE video_studio_stats SET subscribers_gained = 3")
    conn.close()
    assert listed(client, f"sort=subs&order={order}")["videos"][0]["title"] == "long1"


def test_no_24h_column_while_no_listed_video_has_the_figure(client, tmp_path):
    assert listed(client)["has_24h"] is False
    conn = connect(database.URL)
    with conn.transaction():
        conn.execute("UPDATE videos SET views_24h = 3 WHERE platform_id = 'long1'")
    conn.close()
    assert listed(client)["has_24h"] is True
    assert listed(client, "q=short")["has_24h"] is False
