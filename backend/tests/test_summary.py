"""The Summary tab: period figures from Google or the public history, verdicts and order."""

from datetime import UTC, date, datetime, timedelta

import database as test_database
import pytest

# One clock: `make_video` dates everything from this NOW.
from test_overview import NOW, make_video
from test_videos import LORE, add_channel, make_client

from viewflare.analytics import channel_analytics, overview, verdict
from viewflare.content.history import DAY
from viewflare.core.db import connect

END = date(2026, 6, 30)


def day(back: int) -> str:
    return (END - timedelta(days=back)).isoformat()


@pytest.mark.parametrize(
    ("videos", "current", "usual", "word"),
    [
        (2, 900, 100, "Too early"),
        (5, 900, None, "Too early"),
        (5, None, 100, "Too early"),
        (5, 49, 3, "Quiet"),
        (5, 80, 0, "Growing"),
        (5, 115, 100, "Growing"),
        (5, 114, 100, "Steady"),
        (5, 86, 100, "Steady"),
        (5, 85, 100, "Slowing"),
    ],
)
def test_verdict_rules(videos, current, usual, word):
    found, reason = verdict.of(videos=videos, current=current, usual=usual, days=28)

    assert found == word
    assert reason


@pytest.mark.parametrize(("usual", "current"), [(1000, 1400), (162, 313), (1000, 7500)])
def test_the_reason_is_the_usual_and_nothing_else(usual, current):
    assert verdict.of(videos=5, current=current, usual=usual, days=7)[1] == f"usually {usual:,}"


@pytest.mark.parametrize(
    ("usual", "current", "change"),
    [
        # A percentage on a big enough base, up to a doubling; beyond either, none.
        (1000, 1400, 0.4),
        (1000, 600, -0.4),
        (162, 313, None),
        (1000, 7500, None),
    ],
)
def test_a_percentage_is_never_inflated(usual, current, change):
    assert verdict.percent(usual, current) == change


def weekly(*views: int) -> dict:
    """One day of views in each full week before `END`, the latest first."""
    return {day(1 + 7 * index): found for index, found in enumerate(views)}


@pytest.mark.parametrize(
    ("views", "usual"),
    [
        ((100, 100, 100), None),  # three weeks are not enough
        ((100, 5000, 100, 100), 100),  # one hit week does not move it
        ((100, 0, 100, 100), 100),  # nor does one empty week
    ],
)
def test_the_usual_week_is_the_median_of_the_weeks_before(views, usual):
    first = END - timedelta(days=7 * len(views))

    assert verdict.usual(weekly(*views), first, END, 7) == usual
    assert verdict.usual(weekly(*views), first, END, 14) == (usual and usual * 2)


def test_channels_needing_attention_come_first():
    rows = [
        ("Growing", 0.5),
        ("No YouTube", None),
        ("Slowing", -0.2),
        ("Too early", None),
        ("Slowing", -0.6),
        ("Steady", 0.0),
        ("Quiet", None),
    ]

    assert sorted(rows, key=lambda row: verdict.rank(*row)) == [
        ("Slowing", -0.6),
        ("Slowing", -0.2),
        ("Quiet", None),
        ("Steady", 0.0),
        ("Growing", 0.5),
        ("Too early", None),
        ("No YouTube", None),
    ]


def connect_google(conn, account_id: int, synced: str, rows: dict[str, tuple]) -> None:
    """A Google connection with `{day: (views, gained, lost)}`."""
    conn.execute(
        "INSERT INTO google_connections (account_id, refresh_token, scope) VALUES (%s, 'x', 'y')",
        (account_id,),
    )
    conn.execute(
        "INSERT INTO channel_analytics_syncs (account_id, synced_at) VALUES (%s, %s)",
        (account_id, synced),
    )
    conn.executemany(
        "INSERT INTO channel_analytics_days "
        "(account_id, day, format, views, subscribers_gained, subscribers_lost) "
        "VALUES (%s, %s, 'video', %s, %s, %s)",
        [(account_id, found, *values) for found, values in rows.items()],
    )


@pytest.fixture
def database(tmp_path):
    with make_client(tmp_path):
        first = add_channel(tmp_path, "Lore", LORE)
        second = add_channel(tmp_path, "Other", "UC-other")
    conn = connect(test_database.URL)
    accounts = dict(conn.execute("SELECT channel_id, id FROM accounts").fetchall())
    yield conn, accounts[first], accounts[second]
    conn.close()


def test_google_period_ends_on_the_last_day_and_is_compared_with_usual_weeks(database):
    conn, lore, other = database
    connect_google(
        conn,
        lore,
        "2026-07-02T10:00:00Z",
        {
            day(34): (0, 0, 0),
            day(31): (100, 0, 0),
            day(24): (300, 0, 0),
            day(17): (100, 0, 0),
            day(10): (100, 1, 0),
            day(6): (300, 5, 2),
            day(2): (100, 0, 1),  # quiet since: these days have no rows
        },
    )
    connect_google(conn, other, "2026-07-02T10:00:01Z", {day(0): (1, 0, 0)})

    found = channel_analytics.period_figures(conn, [lore], 7)

    assert (found["through"], found["views"], found["usual"]) == (day(0), 400, 100)
    assert (found["net_subscribers"], found["comparable_from"]) == (2, None)
    assert found["daily_views"] == [
        [day(back), {6: 300, 2: 100}.get(back, 0)] for back in range(6, -1, -1)
    ]


def test_google_history_that_is_too_short_has_no_usual(database):
    conn, lore, _ = database
    connect_google(conn, lore, "2026-07-02T10:00:00Z", {day(20): (100, 0, 0), day(0): (100, 0, 0)})

    found = channel_analytics.period_figures(conn, [lore], 7)

    assert found["usual"] is None
    assert found["comparable_from"] == END + timedelta(days=14)


def test_an_account_not_synced_lately_stops_at_its_own_days(database):
    conn, lore, other = database
    connect_google(conn, lore, "2026-06-20T10:00:00Z", {day(12): (100, 0, 0)})
    connect_google(conn, other, "2026-07-02T10:00:00Z", {day(0): (1, 0, 0)})

    assert channel_analytics.period_figures(conn, [lore], 7)["through"] == day(12)


def test_google_figures_need_every_account_of_the_channel(database):
    conn, lore, other = database
    connect_google(conn, lore, "2026-07-02T10:00:00Z", {day(0): (100, 0, 0)})

    assert channel_analytics.period_figures(conn, [lore, other], 7) is None
    assert channel_analytics.period_figures(conn, [], 7) is None


def test_missing_subscriber_figures_are_not_zero(database):
    conn, lore, _ = database
    connect_google(conn, lore, "2026-07-02T10:00:00Z", {day(0): (100, None, None)})

    assert channel_analytics.period_figures(conn, [lore], 7)["net_subscribers"] is None


def card(conn, account_id: int, videos: list, **options) -> dict:
    channel = {"id": 1, "name": "Lore", "avatar_url": None, "emails_unread": None}
    accounts = [{"id": account_id, "subscribers": 12}]
    return overview._card(conn, channel, accounts, videos, NOW, days=7, **options)


USUAL = (34, 31, 24, 17, 10)


def usual_weeks(views: int) -> dict:
    """History from five weeks back, with `views` in each of the four weeks before the last."""
    return {day(back): (views if back != 34 else 0, 0, 0) for back in USUAL}


def test_the_card_takes_google_when_connected_and_public_history_otherwise(database):
    conn, lore, _ = database
    old = {40 * DAY: 0, 34 * DAY: 50, 27 * DAY: 100, 20 * DAY: 150, 13 * DAY: 200, 7 * DAY: 250}
    videos = [make_video(50 * DAY, old | {0: 550}, id=number) for number in range(3)]

    public = card(conn, lore, videos)
    rows = usual_weeks(1000) | {day(0): (600, 3, 1)}
    connect_google(conn, lore, "2026-07-02T10:00:00Z", rows)
    google = card(conn, lore, videos)
    switched_off = card(conn, lore, videos, studio=False)

    assert (public["source"], public["views"]) == ("public", 900)
    assert (public["net_subscribers"], public["through"]) == (None, None)
    assert (google["source"], google["views"], google["change"]) == ("google", 600, -0.4)
    assert (google["net_subscribers"], google["verdict"]["word"]) == (2, "Slowing")
    assert switched_off["source"] == "public"


# A brand-new channel: three long videos (200, 1,500 and 200 views) and a Short (200).
NEW = (("a", 200, 600), ("b", 1500, 600), ("c", 200, 600), ("s", 200, 30))


def test_a_brand_new_channel_gets_no_conclusion_and_no_percentage(database):
    conn, lore, _ = database
    connect_google(conn, lore, "2026-07-02T10:00:00Z", {day(13): (200, 0, 0), day(0): (1900, 0, 0)})
    videos = [
        make_video(5 * DAY, {0: views}, id=number, duration=seconds)
        for number, (_, views, seconds) in enumerate(NEW)
    ]

    found = card(conn, lore, videos)

    assert (found["verdict"]["word"], found["change"]) == ("Too early", None)
    assert "%" not in found["verdict"]["reason"]


def one_hit(conn, lore, views: int, hit: int) -> dict:
    """An ordinary history of 1,000 a week, then `views`, `hit` of them from one video."""
    # The videos of this test are dated from now, so are the figures.
    yesterday = date.fromtimestamp(NOW) - timedelta(days=1)
    rows = {
        (yesterday - timedelta(days=back)).isoformat(): (found, 0, 0)
        for back, found in ((34, 0), (31, 1000), (24, 1000), (17, 1000), (10, 1000), (0, views))
    }
    connect_google(conn, lore, f"{date.fromtimestamp(NOW)}T23:00:00Z", rows)
    videos = [make_video(50 * DAY, {50 * DAY: 0, 8 * DAY: 500, 0: 600}, id=n) for n in (1, 2)]
    videos.append(make_video(5 * DAY, {2 * DAY: hit, DAY // 2: hit, 0: hit}, id=3))
    return card(conn, lore, videos)


def test_growing_only_thanks_to_one_video_is_not_growing(database):
    conn, lore, _ = database

    found = one_hit(conn, lore, 2500, 1800)

    assert found["verdict"]["word"] == "Mostly one video"
    assert found["verdict"]["reason"].startswith("Mostly one video: ")
    assert found["change"] is None


def test_growing_even_without_its_best_video_stays_growing(database):
    conn, lore, _ = database

    found = one_hit(conn, lore, 4000, 2100)

    assert found["verdict"]["word"] == "Growing"
    assert "mostly one video: " in found["verdict"]["reason"]


def test_a_steadily_growing_channel_reads_as_growing(database):
    conn, lore, _ = database
    rows = {day(34): (0, 0, 0), day(31): (700, 0, 0), day(24): (800, 0, 0)}
    rows |= {day(17): (900, 0, 0), day(10): (1000, 0, 0)}
    rows |= {day(back): (170, 0, 0) for back in range(7)}
    connect_google(conn, lore, "2026-07-02T10:00:00Z", rows)
    videos = [make_video(30 * DAY, id=number) for number in range(3)]

    found = card(conn, lore, videos)

    assert (found["verdict"]["word"], found["change"]) == ("Growing", 0.4)


def test_a_new_channel_is_too_early_and_shows_no_percentage(database):
    conn, lore, _ = database

    found = card(conn, lore, [make_video(DAY, {0: 90})])

    assert (found["verdict"]["word"], found["change"]) == ("Too early", None)
    assert found["video"]["reason"] == "Most viewed of the last 7 days: 100 views"


def test_a_channel_with_too_few_videos_shows_no_percentage(database):
    conn, lore, _ = database
    connect_google(conn, lore, "2026-07-02T10:00:00Z", {day(13): (400, 0, 0), day(0): (0, 0, 0)})

    found = card(conn, lore, [make_video(3 * DAY)])

    assert (found["verdict"]["word"], found["change"]) == ("Too early", None)


def test_a_channel_without_a_new_video_says_since_when(database):
    conn, lore, _ = database

    found = card(conn, lore, [make_video(30 * DAY), make_video(14 * DAY, id=2)])
    lately = card(conn, lore, [make_video(13 * DAY)])

    since = datetime.fromtimestamp(NOW - 14 * DAY, UTC).date()
    assert found["verdict"]["word"] == "No new video"
    assert found["verdict"]["reason"] == f"No new video since {since:%b} {since.day}"
    assert lately["verdict"]["word"] == "Too early"


def series(*views: int) -> list:
    return [[day(back), found] for back, found in zip(range(len(views))[::-1], views, strict=True)]


@pytest.mark.parametrize(
    ("daily", "since"),
    [
        # The last three days are all under half of a usual day.
        (series(100, 100, 120, 110, 40, 30, 20), END - timedelta(days=2)),
        # One day back up: ordinary noise, not a fall.
        (series(100, 100, 120, 110, 40, 60, 20), None),
        (series(100, 100, 120, 110, 100, 90, 20), None),
        # Too few views for a usual day, or too few days.
        (series(12, 10, 14, 11, 1, 0, 0), None),
        (series(100, 100, 100, 1, 1, 1), None),
    ],
)
def test_a_fall_at_the_end_of_a_period(daily, since):
    assert verdict.slowing_since(daily) == since


def test_a_rise_that_ends_in_a_fall_says_both(database):
    conn, lore, _ = database
    rows = usual_weeks(1000)
    rows |= {day(back): (400 if back > 2 else 20, 0, 0) for back in range(7)}
    connect_google(conn, lore, "2026-07-02T10:00:00Z", rows)
    videos = [make_video(30 * DAY, id=number) for number in range(3)]

    found = card(conn, lore, videos)

    assert found["verdict"]["word"] == "Slowing lately"
    assert found["verdict"]["reason"] == "usually 1,000 · slowing since Jun 28"


def test_google_history_gives_the_day_it_can_be_compared(database):
    conn, lore, _ = database
    connect_google(conn, lore, "2026-07-02T10:00:00Z", {day(10): (1, 0, 0), day(0): (1, 0, 0)})

    found = channel_analytics.period_figures(conn, [lore], 7)

    assert found["comparable_from"] == END + timedelta(days=24)


def test_overview_carries_highlights_only_across_all_channels(database):
    conn, lore, _ = database
    auto = {"enabled": True, "off_reason": None, "last_run": None, "next_run_at": None}

    everything = overview.build(conn, auto, NOW, days=7)
    one = overview.build(conn, auto, NOW, days=7, channel_id=1)

    assert everything["highlights"] == {"compared": False, "works": None, "fix": None}
    assert "moment" in everything and "total" not in everything
    assert one["highlights"] is None
