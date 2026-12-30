"""Growth: each step against the channel's own past, and the next steps that follow."""

from datetime import date, timedelta

import database
import pytest
from test_studio import client

from viewflare.core.db import connect

__all__ = ["client"]  # a fixture shared with the Studio tests

END = date(2026, 12, 20)
DAYS = 7


def day(back: int) -> str:
    return (END - timedelta(days=back)).isoformat()


class Db:
    """Made-up rows, written straight into the database of the app under test."""

    def __init__(self, path):
        self.path = path

    def run(self, sql: str, *values) -> int:
        conn = connect(self.path)
        try:
            with conn.transaction():
                returns_id = sql.startswith(
                    ("INSERT INTO channels", "INSERT INTO accounts", "INSERT INTO videos")
                )
                cursor = conn.execute(sql + " RETURNING id" * returns_id, values or None)
                return cursor.fetchone()[0] if returns_id else 0
        finally:
            conn.close()

    def channel(self, name="Lore", *, connected=True) -> tuple[int, int]:
        channel = self.run("INSERT INTO channels (name) VALUES (%s)", name)
        account = self.run(
            "INSERT INTO accounts (channel_id, platform, platform_id) VALUES (%s, 'youtube', %s)",
            channel,
            f"UC{name}",
        )
        if connected:
            self.run(
                "INSERT INTO google_connections (account_id, refresh_token, scope) "
                "VALUES (%s, 'x', 'x')",
                account,
            )
        return channel, account

    def video(
        self, account, key, back, *, format="video", views=100, watched=None, subscribers=None
    ) -> int:
        video = self.run(
            "INSERT INTO videos (account_id, platform_id, title, published_at, synced_at, "
            "format, views) VALUES (%s, %s, %s, %s, %s, %s, %s)",
            account,
            key,
            f"Video {key}",
            f"{day(back)}T12:00:00Z",
            f"{day(0)}T12:00:00Z",
            format,
            views,
        )
        if watched is not None or subscribers is not None:
            self.run(
                "INSERT INTO video_studio_stats (video_id, avg_view_percentage, "
                "subscribers_gained, updated_at) VALUES (%s, %s, %s, %s)",
                video,
                watched,
                subscribers,
                day(0),
            )
        return video

    def days(
        self, account, back, *, format="video", views=0, watched=None, gained=0, lost=0
    ) -> None:
        self.run(
            "INSERT INTO channel_analytics_days (account_id, day, format, views, "
            "avg_view_percentage, subscribers_gained, subscribers_lost) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            account,
            day(back),
            format,
            views,
            watched,
            gained,
            lost,
        )

    def reach(self, account, key, back, impressions, rate) -> None:
        self.run(
            "INSERT INTO video_reach_days (account_id, video_platform_id, day, impressions, "
            "clicks) VALUES (%s, %s, %s, %s, %s)",
            account,
            key,
            day(back).replace("-", ""),
            impressions,
            impressions * rate,
        )

    def switch(self, channel, feature) -> None:
        self.run(
            "INSERT INTO channel_features (channel_id, feature, enabled) VALUES (%s, %s, false)",
            channel,
            feature,
        )


@pytest.fixture
def db(client, tmp_path) -> Db:
    return Db(database.URL)


def growth(client, channel=None, period="7") -> list[dict]:
    params = {"period": period} | ({} if channel is None else {"channel_id": channel})
    response = client.get("/api/growth", params=params)
    assert response.status_code == 200
    return response.json()["channels"]


def only(client, channel) -> dict:
    (card,) = growth(client, channel)
    return card


def cell(value, previous, *, change=None, move=None) -> dict:
    """A count as the API gives it, compared with the usual."""
    return {"value": value, "previous": previous, "change": change, "move": move, "usual": True}


def two_weeks(db, account, *, previous: dict, current: dict, format="video") -> None:
    """Four usual weeks of `previous` before the period, the last one being the period before,
    then `current`."""
    db.days(account, 34, format=format)
    for back in (31, 24, 17, 10):
        db.days(account, back, format=format, **previous)
    db.days(account, 0, format=format, **current)


def test_each_step_is_compared_with_the_period_before_and_the_worst_is_marked(client, db):
    channel, account = db.channel()
    db.video(account, "old", 10, views=900)
    db.video(account, "new", 2, views=80, watched=20, subscribers=2)
    two_weeks(
        db,
        account,
        previous={"views": 1000, "watched": 50.0, "gained": 30},
        current={"views": 800, "watched": 49.0, "gained": 12, "lost": 1},
    )
    db.reach(account, "old", 34, 0, 0)
    for back in (31, 24, 17, 10):
        db.reach(account, "old", back, 4000, 0.05)
    db.reach(account, "new", 0, 3000, 0.02)

    funnel = only(client, channel)["funnel"]

    steps = funnel["steps"]
    assert steps["shown"]["long"] == cell(3000, 4000, change=-0.25, move=-0.25)
    assert steps["clicked"]["long"]["value"] == pytest.approx(0.02)
    # A rate has no percentage: the two figures say it.
    assert steps["clicked"]["long"]["change"] is None
    assert steps["clicked"]["long"]["move"] == pytest.approx(-0.6)
    assert steps["clicked"]["long"]["clicks"] == pytest.approx(60)
    assert steps["views"]["long"] == cell(800, 1000, change=-0.2, move=-0.2) | {"share": 1}
    assert steps["watched"]["long"]["move"] == pytest.approx(-0.02)
    # 30 usually, 11 now: too small a base for a percentage.
    assert funnel["subscribers"] == cell(11, 30, move=-0.633)
    assert funnel["weakest"] == {"step": "subscribers", "format": None}
    assert funnel["summary"] == ("Weakest step: net subscribers, +11, usually +30.")
    assert funnel["formats"] == ["long"]


def test_shares_are_weighted_by_views_and_rates_by_impressions(client, db):
    channel, account = db.channel()
    db.video(account, "a", 3)
    db.video(account, "b", 3)
    db.days(account, 1, views=900, watched=10.0)
    db.days(account, 0, views=100, watched=90.0)
    db.reach(account, "a", 1, 900, 0.01)
    db.reach(account, "b", 0, 100, 0.11)

    steps = only(client, channel)["funnel"]["steps"]

    assert steps["watched"]["long"]["value"] == pytest.approx(18)  # not (10 + 90) / 2
    assert steps["clicked"]["long"]["value"] == pytest.approx(0.02)  # not (1 % + 11 %) / 2


def test_shorts_and_long_videos_are_never_added_in_a_rate(client, db):
    channel, account = db.channel()
    db.video(account, "l", 3)
    db.video(account, "s", 3, format="short")
    db.video(account, "live", 3, format="live")
    db.days(account, 0, views=100, watched=40.0)
    db.days(account, 0, format="short", views=300, watched=120.0)
    db.reach(account, "l", 0, 1000, 0.10)
    db.reach(account, "s", 0, 500, 0.02)
    db.reach(account, "live", 0, 9999, 0.5)

    funnel = only(client, channel)["funnel"]

    assert funnel["formats"] == ["long", "shorts"]
    steps = funnel["steps"]
    assert (steps["views"]["long"]["share"], steps["views"]["shorts"]["share"]) == (0.25, 0.75)
    assert steps["clicked"]["long"]["value"] == pytest.approx(0.10)
    assert steps["clicked"]["shorts"]["value"] == pytest.approx(0.02)
    assert steps["shown"]["long"]["value"] == 1000
    assert steps["watched"]["shorts"]["value"] == 120


def test_without_a_previous_period_nothing_is_compared_and_the_day_is_said(client, db):
    channel, account = db.channel()
    db.video(account, "a", 3)
    db.days(account, 5, views=500, watched=30.0, gained=20)
    db.days(account, 0, views=10, watched=5.0)
    db.reach(account, "a", 5, 1000, 0.1)

    card = only(client, channel)
    funnel = card["funnel"]

    assert funnel["steps"]["views"]["long"]["value"] == 510
    assert funnel["steps"]["views"]["long"]["previous"] is None
    assert funnel["steps"]["views"]["long"]["change"] is None
    assert funnel["subscribers"]["change"] is None
    assert funnel["weakest"] is None and card["actions"] == []
    assert funnel["summary"].startswith("Not enough to compare yet")
    # History from Dec 15: four weeks and a period of it are there on Jan 18.
    assert any("compared from Jan 18, 2027" in note for note in funnel["notes"])
    assert any("history from Dec 15" in note for note in funnel["notes"])


def test_too_little_traffic_is_not_a_weak_step(client, db):
    channel, account = db.channel()
    db.video(account, "a", 10)
    two_weeks(db, account, previous={"views": 40, "gained": 5}, current={"views": 1})
    db.reach(account, "a", 14, 1, 0)
    db.reach(account, "a", 10, 150, 0.1)
    db.reach(account, "a", 0, 10, 0)

    funnel = only(client, channel)["funnel"]

    assert funnel["weakest"] is None
    assert funnel["steps"]["views"]["long"]["change"] is None
    assert funnel["steps"]["shown"]["long"]["change"] is None


def test_zero_impressions_give_no_click_rate(client, db):
    channel, account = db.channel()
    db.video(account, "a", 3)
    db.reach(account, "a", 0, 0, 0)

    steps = only(client, channel)["funnel"]["steps"]

    assert steps["shown"]["long"]["value"] == 0
    assert steps["clicked"]["long"]["value"] is None
    # No daily figures at all: unknown, not zero.
    assert steps["views"]["long"]["value"] is None


def test_a_handful_of_impressions_gives_no_click_rate(client, db):
    channel, account = db.channel()
    db.video(account, "a", 3)
    db.reach(account, "a", 0, 11, 0)

    steps = only(client, channel)["funnel"]["steps"]

    assert steps["shown"]["long"]["value"] == 11
    assert steps["clicked"]["long"]["value"] is None


def test_a_missing_figure_is_unknown_not_zero(client, db):
    channel, account = db.channel()
    two_weeks(db, account, previous={"views": 100, "gained": 20}, current={"views": 100})
    db.run("UPDATE channel_analytics_days SET subscribers_gained = NULL WHERE day = %s", day(0))

    funnel = only(client, channel)["funnel"]

    assert funnel["subscribers"] == {
        "value": None,
        "previous": None,
        "change": None,
        "move": None,
        "usual": True,
    }


def test_no_move_of_15_percent_says_so_and_offers_nothing(client, db):
    channel, account = db.channel()
    two_weeks(db, account, previous={"views": 100}, current={"views": 90})

    card = only(client, channel)

    assert card["funnel"]["weakest"] is None
    assert card["funnel"]["summary"] == "No step that can be compared fell by 15% or more."
    assert card["actions"] == []


def test_fewer_uploads_are_named_when_views_fall(client, db):
    channel, account = db.channel()
    db.video(account, "small", 9, views=10)
    best = db.video(account, "best", 10, views=900)
    db.video(account, "new", 1)
    two_weeks(db, account, previous={"views": 1000}, current={"views": 400})

    (action,) = only(client, channel)["actions"]

    assert action["videoId"] == best
    assert action["finding"] == "Fewer new long videos, and fewer views."
    assert action["number"] == "1 new against 2 the 7 days before; views 400, usually 1,000."
    assert action["step"].startswith("Publish as often as before")


def test_views_falling_with_as_many_uploads_give_no_step(client, db):
    channel, account = db.channel()
    db.video(account, "old", 10)
    db.video(account, "new", 1)
    two_weeks(db, account, previous={"views": 1000}, current={"views": 400})

    assert only(client, channel)["actions"] == []


def test_a_lower_click_rate_points_at_the_weakest_thumbnail(client, db):
    channel, account = db.channel()
    db.video(account, "good", 3)
    weak = db.video(account, "weak", 3)
    db.video(account, "tiny", 3)
    db.reach(account, "good", 14, 1, 0)
    db.reach(account, "good", 10, 1000, 0.10)
    db.reach(account, "good", 0, 800, 0.07)
    db.reach(account, "weak", 0, 200, 0.02)
    db.reach(account, "tiny", 0, 50, 0.0)  # too few impressions to be an example

    (action,) = only(client, channel)["actions"]

    assert action["videoId"] == weak
    assert action["step"] == "Give this one a new thumbnail or title first."
    assert action["number"] == (
        "5.7% against 10.0% in the 7 days before. This one: 2.0% on 200 impressions."
    )
    assert not action["works"]


def test_watched_and_subscribers_point_at_videos_of_the_period(client, db):
    channel, account = db.channel()
    db.video(account, "before", 10, watched=1, subscribers=99)
    early = db.video(account, "early", 2, watched=12, subscribers=1)
    liked = db.video(account, "liked", 3, watched=60, subscribers=4)
    db.video(account, "unseen", 1, views=3, watched=2)
    two_weeks(
        db,
        account,
        previous={"views": 100, "watched": 60.0, "gained": 40},
        current={"views": 100, "watched": 30.0, "gained": 5},
    )

    actions = only(client, channel)["actions"]

    assert [(a["videoId"], a["works"]) for a in actions] == [(liked, False), (early, False)]
    assert actions[0]["finding"] == "Fewer net subscribers than usual."
    assert actions[1]["number"] == "30% against 60% in the 7 days before. This one: 12%."


def test_what_rose_is_something_to_repeat_and_falls_come_first(client, db):
    channel, account = db.channel()
    best = db.video(account, "best", 2, watched=70)
    weak = db.video(account, "weak", 2, format="short", watched=10)
    two_weeks(
        db,
        account,
        previous={"views": 100, "watched": 20.0},
        current={"views": 100, "watched": 50.0},
    )
    two_weeks(
        db,
        account,
        previous={"views": 100, "watched": 80.0},
        current={"views": 100, "watched": 40.0},
        format="short",
    )

    actions = only(client, channel)["actions"]

    assert [(a["videoId"], a["works"]) for a in actions] == [(weak, False), (best, True)]


def test_a_channel_without_youtube_google_or_with_the_switch_off_says_so(client, db):
    db.run("INSERT INTO channels (name) VALUES ('Empty')")
    loose, _ = db.channel("Loose", connected=False)
    off, account = db.channel("Off")
    db.days(account, 0, views=100)
    db.switch(off, "studio_metrics")
    waiting, _ = db.channel("Waiting")

    cards = growth(client)

    assert [card["state"] for card in cards] == ["no_youtube", "connect", "off", "waiting"]
    assert all(card["funnel"] is None and card["actions"] == [] for card in cards)
    assert cards[2]["sources"]["reach"] is None
    assert "off for this channel" in cards[2]["sources"]["reach_note"]


def test_views_by_source_keep_shorts_apart_and_say_click_rate_is_not_there_yet(client, db):
    channel, account = db.channel()
    db.video(account, "l", 3)
    db.video(account, "s", 3, format="short")
    for video, source, views in (
        ("l", "YT_SEARCH", 30),
        ("s", "SHORTS", 500),
        ("", "SHORTS", 999),  # the channel's own split is not added again
    ):
        db.run(
            "INSERT INTO traffic_views (account_id, video_platform_id, source, views) "
            "VALUES (%s, %s, %s, %s)",
            account,
            video,
            source,
            views,
        )

    sources = only(client, channel)["sources"]

    assert sources["long"] == [{"source": "search", "label": "Search", "views": 30}]
    assert sources["shorts"] == [{"source": "shorts", "label": "Shorts feed", "views": 500}]
    assert sources["reach"] is None and "not delivered" in sources["reach_note"]


def test_click_rate_by_source_covers_the_period_and_shows_a_failed_report(client, db):
    channel, account = db.channel()
    db.video(account, "l", 3)
    db.run("INSERT INTO reach_source_jobs (account_id, error) VALUES (%s, 'Quota')", account)
    assert only(client, channel)["sources"]["reach_note"].endswith("fetched: Quota")

    for back, impressions in ((0, 100), (6, 100), (7, 5000)):  # the last one is older
        db.run(
            "INSERT INTO video_reach_source_days (account_id, day, video_platform_id, source, "
            "impressions, clicks) VALUES (%s, %s, 'l', '5', %s, 10)",
            account,
            day(back).replace("-", ""),
            impressions,
        )

    sources = only(client, channel)["sources"]

    assert sources["reach_note"] is None and sources["reach_through"] == day(0)
    assert sources["reach"]["long"]["impressions"] == 200
    assert sources["reach"]["long"]["ctr"] == pytest.approx(0.1)


def test_traffic_sources_off_hides_them(client, db):
    channel, _ = db.channel()
    db.switch(channel, "traffic_sources")

    assert only(client, channel)["sources"] == {"enabled": False}


def test_an_unknown_channel_gives_nothing_and_the_period_is_checked(client, db):
    db.channel()
    assert growth(client, 999) == []
    assert client.get("/api/growth", params={"period": "14"}).status_code == 422


def shown(db, account, key, previous: tuple[int, float], current: tuple[int, float]) -> None:
    """One video's impressions and click rate: each usual week as `previous`, the last one
    being the period before, then `current`."""
    for back in (28, 21, 14, 7):
        db.reach(account, key, back, *previous)
    db.reach(account, key, 0, *current)


def reach_history(db, account) -> None:
    db.reach(account, "seen", 34, 1, 0)


def overview(client, period="7") -> dict:
    response = client.get("/api/overview", params={"period": period})
    assert response.status_code == 200
    return response.json()


def test_a_short_shows_its_click_rate_and_is_never_judged_on_it(client, db):
    channel, account = db.channel()
    db.video(account, "s", 3, format="short")
    reach_history(db, account)
    shown(db, account, "s", (2000, 0.08), (2000, 0.02))
    two_weeks(db, account, previous={"views": 100}, current={"views": 100}, format="short")

    card = only(client, channel)
    cell = card["funnel"]["steps"]["clicked"]["shorts"]

    assert (cell["value"], cell["previous"], cell["change"]) == (0.02, 0.08, None)
    assert card["funnel"]["weakest"] is None
    assert card["actions"] == []


@pytest.mark.parametrize(("rate", "change"), [(0.022, None), (0.023, -0.4894)])
def test_a_click_rate_is_compared_only_on_enough_clicks(client, db, rate, change):
    # 2000 impressions in both periods; the later one holds 44 clicks, then 46.
    channel, account = db.channel()
    db.video(account, "a", 12)
    reach_history(db, account)
    shown(db, account, "a", (2000, 0.045), (2000, rate))

    cell = only(client, channel)["funnel"]["steps"]["clicked"]["long"]

    assert cell["move"] == (None if change is None else pytest.approx(change, abs=1e-3))


def test_a_fall_that_one_video_explains_names_it_and_spares_the_channel(client, db):
    channel, account = db.channel()
    db.video(account, "good", 20)
    db.video(account, "bad", 3)
    reach_history(db, account)
    shown(db, account, "good", (2000, 0.05), (2000, 0.05))
    db.reach(account, "bad", 0, 6000, 0.01)

    card = only(client, channel)

    assert card["funnel"]["weakest"] is None
    assert card["funnel"]["summary"] == (
        "The lower click rate of long videos comes from one video, “Video bad”, "
        "not from the channel."
    )
    (action,) = [a for a in card["actions"] if not a["works"]]
    assert action["videoTitle"] == "Video bad"
    assert "the others: 5.0%" in action["number"]
    fix = overview(client)["highlights"]["fix"]
    assert (fix["video_title"], fix["title"]) == (
        "Video bad",
        "One video pulls down the click rate of long videos",
    )
    assert fix["figures"] == "1.0% on 6,000 impressions · others 5.0%"


def test_a_rate_that_fell_while_more_was_shown_and_clicks_held_is_not_weak(client, db):
    channel, account = db.channel()
    db.video(account, "a", 20)
    db.video(account, "b", 20)
    reach_history(db, account)
    for key in ("a", "b"):
        shown(db, account, key, (2000, 0.05), (4000, 0.03))

    funnel = only(client, channel)["funnel"]

    assert funnel["weakest"] is None
    assert funnel["summary"].startswith("No step is called weak: the click rate fell")


def test_overview_gives_the_clearest_rise_and_problem_of_all_channels(client, db):
    _, up = db.channel("Up")
    _, down = db.channel("Down")
    two_weeks(db, up, previous={"views": 100}, current={"views": 300})
    two_weeks(db, down, previous={"views": 1000}, current={"views": 400})

    found = overview(client)["highlights"]

    assert found["compared"] is True
    assert (found["works"]["channel"], found["works"]["title"]) == (
        "Up",
        "Views of long videos up",
    )
    assert found["works"]["figures"] == "300 · usually 100"
    assert (found["fix"]["channel"], found["fix"]["title"]) == (
        "Down",
        "Views of long videos down 60%",
    )
    # Nothing says what to do about views that fell with as many uploads.
    assert found["fix"]["step"] is None


def test_overview_stays_quiet_without_enough_to_compare(client, db):
    _, account = db.channel()
    two_weeks(db, account, previous={"views": 10}, current={"views": 30})

    assert overview(client)["highlights"] == {"compared": False, "works": None, "fix": None}


def test_a_rise_that_is_ending_is_still_shown_and_said_to_be_ending(client, db):
    _, account = db.channel()
    for number in range(3):
        db.video(account, f"v{number}", 40)
    db.days(account, 34)
    for back in (31, 24, 17, 10):
        db.days(account, back, views=100)
    for back in range(7):
        db.days(account, back, views=400 if back > 2 else 20)

    works = overview(client)["highlights"]["works"]

    assert works["title"] == "Views of long videos up"
    assert works["figures"] == "1,660 · usually 100 · slowing since Dec 18"


def test_one_empty_earlier_week_does_not_move_the_usual(client, db):
    channel, account = db.channel()
    db.days(account, 34)
    for back in (31, 17, 10):  # nothing at all in the third week before
        db.days(account, back, views=1000)
    db.days(account, 0, views=1100)

    cell_ = only(client, channel)["funnel"]["steps"]["views"]["long"]

    assert (cell_["previous"], cell_["change"]) == (1000, 0.1)


def test_under_four_earlier_weeks_no_step_is_compared(client, db):
    channel, account = db.channel()
    db.days(account, 20, views=100)
    db.days(account, 10, views=100)
    db.days(account, 0, views=900)

    funnel = only(client, channel)["funnel"]

    assert funnel["steps"]["views"]["long"]["move"] is None
    assert funnel["weakest"] is None


def test_a_fall_with_a_video_to_act_on_comes_before_a_channel_that_stopped(client, db):
    _, stopped = db.channel("Stopped")
    db.video(stopped, "last", 30)
    two_weeks(db, stopped, previous={"views": 1000}, current={"views": 0})
    _, busy = db.channel("Busy")
    db.video(busy, "good", 20)
    db.video(busy, "bad", 3)
    reach_history(db, busy)
    shown(db, busy, "good", (2000, 0.05), (2000, 0.05))
    db.reach(busy, "bad", 0, 6000, 0.01)

    fix = overview(client)["highlights"]["fix"]

    assert (fix["channel"], fix["video_title"]) == ("Busy", "Video bad")
    assert fix["step"] == "Give this one a new thumbnail or title first."


def test_a_channel_without_a_new_video_is_not_told_twice(client, db):
    _, stopped = db.channel("Stopped")
    db.video(stopped, "last", 30)
    two_weeks(db, stopped, previous={"views": 1000}, current={"views": 0})

    assert overview(client)["highlights"]["fix"] is None
