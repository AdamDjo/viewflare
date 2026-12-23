"""The Summary tab: period figures from Google or the public history, verdicts and order."""

from datetime import date, timedelta

import pytest

# One clock: `make_video` dates everything from this NOW.
from test_overview import NOW, make_video
from test_videos import LORE, add_channel, make_client

from viewflare import channel_analytics, overview, verdict
from viewflare.db import connect
from viewflare.history import DAY

END = date(2026, 6, 30)


def day(back: int) -> str:
    return (END - timedelta(days=back)).isoformat()


@pytest.mark.parametrize(
    ("videos", "current", "previous", "covered", "word"),
    [
        (2, 900, 100, True, "Too early"),
        (5, 900, 100, False, "Too early"),
        (5, None, 100, True, "Too early"),
        (5, 49, 3, True, "Quiet"),
        (5, 80, 0, True, "Growing"),
        (5, 115, 100, True, "Growing"),
        (5, 114, 100, True, "Steady"),
        (5, 86, 100, True, "Steady"),
        (5, 85, 100, True, "Slowing"),
    ],
)
def test_verdict_rules(videos, current, previous, covered, word):
    found, reason = verdict.of(
        videos=videos, current=current, previous=previous, covered=covered, days=28
    )

    assert found == word
    assert reason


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
        "INSERT INTO google_connections (account_id, refresh_token, scope) VALUES (?, 'x', 'y')",
        (account_id,),
    )
    conn.execute(
        "INSERT INTO channel_analytics_syncs (account_id, synced_at) VALUES (?, ?)",
        (account_id, synced),
    )
    conn.executemany(
        "INSERT INTO channel_analytics_days "
        "(account_id, day, format, views, subscribers_gained, subscribers_lost) "
        "VALUES (?, ?, 'video', ?, ?, ?)",
        [(account_id, found, *values) for found, values in rows.items()],
    )


@pytest.fixture
def database(tmp_path):
    with make_client(tmp_path):
        first = add_channel(tmp_path, "Lore", LORE)
        second = add_channel(tmp_path, "Other", "UC-other")
    conn = connect(tmp_path / "viewflare.db")
    accounts = dict(conn.execute("SELECT channel_id, id FROM accounts").fetchall())
    yield conn, accounts[first], accounts[second]
    conn.close()


def test_google_periods_are_equal_and_end_on_the_last_available_day(database):
    conn, lore, other = database
    connect_google(
        conn,
        lore,
        "2026-07-02T10:00:00Z",
        {
            day(20): (7, 0, 0),
            day(13): (100, 1, 0),  # first day of the earlier week
            day(7): (100, 0, 0),
            day(6): (300, 5, 2),
            day(2): (100, 0, 1),  # quiet since: these days have no rows
        },
    )
    connect_google(conn, other, "2026-07-02T10:00:01Z", {day(0): (1, 0, 0)})

    found = channel_analytics.period_figures(conn, [lore], 7)

    assert (found["through"], found["views"], found["previous_views"]) == (day(0), 400, 200)
    assert (found["net_subscribers"], found["covered"]) == (2, True)
    assert found["daily_views"] == [
        [day(back), {6: 300, 2: 100}.get(back, 0)] for back in range(6, -1, -1)
    ]


def test_google_history_that_is_too_short_is_not_compared(database):
    conn, lore, _ = database
    connect_google(conn, lore, "2026-07-02T10:00:00Z", {day(10): (100, 0, 0), day(0): (100, 0, 0)})

    found = channel_analytics.period_figures(conn, [lore], 7)

    assert found["covered"] is False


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


def test_the_card_takes_google_when_connected_and_public_history_otherwise(database):
    conn, lore, _ = database
    old = {20 * DAY: 0, 14 * DAY: 100, 7 * DAY: 200, 0: 500}
    videos = [make_video(30 * DAY, old, id=number) for number in range(3)]

    public = card(conn, lore, videos)
    connect_google(conn, lore, "2026-07-02T10:00:00Z", {day(13): (400, 0, 0), day(0): (200, 3, 1)})
    google = card(conn, lore, videos)
    switched_off = card(conn, lore, videos, studio=False)

    assert (public["source"], public["views"], public["change"]) == ("public", 900, 2.0)
    assert (public["net_subscribers"], public["through"]) == (None, None)
    assert (google["source"], google["views"], google["change"]) == ("google", 200, -0.5)
    assert (google["net_subscribers"], google["verdict"]["word"]) == (2, "Slowing")
    assert switched_off["source"] == "public"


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

    since = date.fromtimestamp(NOW - 14 * DAY)
    assert found["verdict"]["word"] == "No new video"
    assert found["verdict"]["reason"] == f"No new video since {since:%b} {since.day}."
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
    rows = {day(13): (100, 0, 0)}
    rows |= {day(back): (400 if back > 2 else 20, 0, 0) for back in range(7)}
    connect_google(conn, lore, "2026-07-02T10:00:00Z", rows)
    videos = [make_video(30 * DAY, id=number) for number in range(3)]

    found = card(conn, lore, videos)

    assert found["verdict"]["word"] == "Slowing lately"
    assert found["verdict"]["reason"] == (
        "Up 1560% on the 7 days before, but slowing since Jun 28."
    )


def test_google_history_gives_the_day_it_can_be_compared(database):
    conn, lore, _ = database
    connect_google(conn, lore, "2026-07-02T10:00:00Z", {day(10): (1, 0, 0), day(0): (1, 0, 0)})

    found = channel_analytics.period_figures(conn, [lore], 7)

    assert found["comparable_from"] == END + timedelta(days=3)


def test_overview_carries_highlights_only_across_all_channels(database):
    conn, lore, _ = database
    auto = {"enabled": True, "off_reason": None, "last_run": None, "next_run_at": None}

    everything = overview.build(conn, auto, NOW, days=7)
    one = overview.build(conn, auto, NOW, days=7, channel_id=1)

    assert everything["highlights"] == {"compared": False, "works": None, "fix": None}
    assert "moment" in everything and "total" not in everything
    assert one["highlights"] is None
