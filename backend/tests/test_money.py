"""Money: where the RPM comes from, what is real, the optional revenue access and the Partner
Program progress. All figures here are made up."""

import json
import logging
from datetime import date, timedelta
from urllib.parse import parse_qs, urlparse

import database
import pytest
from test_studio import SCOPE, FakeGoogle, client, seed, settings_for, sign_in, worker_tick

from viewflare.analytics import money, partner
from viewflare.platforms import google

__all__ = ["client"]  # a fixture shared with the Studio tests

TODAY = date(2026, 12, 24)
END = date(2026, 12, 23)  # the last day Google has views for
ALL_SCOPES = f"{SCOPE} {google.REVENUE_SCOPE}"


def day(back: int) -> str:
    return (END - timedelta(days=back)).isoformat()


class Db:
    def __init__(self, path):
        self.path = path

    def run(self, sql: str, *values) -> int:
        conn = database.connect()
        try:
            with conn.transaction():
                returns_id = sql.startswith(
                    ("INSERT INTO channels", "INSERT INTO accounts", "INSERT INTO videos")
                )
                cursor = conn.execute(sql + " RETURNING id" * returns_id, values or None)
                return cursor.fetchone()[0] if returns_id else 0
        finally:
            conn.close()

    def rows(self, sql: str, *values) -> list:
        conn = database.connect()
        try:
            return conn.execute(sql, values).fetchall()
        finally:
            conn.close()

    def channel(self, name="Lore", *, subscribers=100, scope=SCOPE) -> tuple[int, int]:
        channel = self.run("INSERT INTO channels (name) VALUES (%s)", name)
        account = self.run(
            "INSERT INTO accounts (channel_id, platform, platform_id, subscribers) "
            "VALUES (%s, 'youtube', %s, %s)",
            channel,
            f"UC{name}",
            subscribers,
        )
        if scope:
            self.run(
                "INSERT INTO google_connections (account_id, refresh_token, scope) "
                "VALUES (%s, 'x', %s)",
                account,
                scope,
            )
        return channel, account

    def views(self, account, days, *, format="video", views=100, minutes=60.0, gained=0, skip=0):
        for back in range(skip, days):
            self.run(
                "INSERT INTO channel_analytics_days (account_id, day, format, views, "
                "watch_minutes, subscribers_gained, subscribers_lost) VALUES (%s,%s,%s,%s,%s,%s,0)",
                account,
                day(back),
                format,
                views,
                minutes,
                gained,
            )

    def revenue(self, account, days, amount, *, format="video", late=0):
        for back in range(late, days):
            self.run(
                "INSERT INTO revenue_days VALUES (%s, %s, %s, %s, 'USD')",
                account,
                day(back),
                format,
                amount,
            )

    def build(self, days=28, channel_id=None, today=TODAY):
        conn = database.connect()
        try:
            return money.build(conn, days, channel_id, today)
        finally:
            conn.close()

    def rpm(self, channel, currency="USD", **ranges):
        conn = database.connect()
        try:
            money.set_rpm(conn, channel, currency, ranges)
        finally:
            conn.close()


@pytest.fixture
def db(client, tmp_path):
    return Db(database.APP_URL)


def lines(card: dict) -> dict:
    return {line["format"]: line for line in card["lines"]}


# --- where the RPM comes from ------------------------------------------------------------


def test_no_rpm_gives_no_number(db):
    _, account = db.channel()
    db.views(account, 28)
    (card,) = db.build()
    assert card["total"] is None and card["monetized"] is None
    for line in card["lines"]:
        assert line["source"] is None and line["low"] is None and line["revenue"] is None


def test_typed_rpm_gives_a_range_per_format_never_mixed(db):
    channel, account = db.channel()
    db.views(account, 28, views=1000)
    db.views(account, 28, format="short", views=5000)
    db.rpm(channel, video=("2", "3,5"), short=("0,02", "0.06"))
    (card,) = db.build()
    long, shorts = lines(card)["video"], lines(card)["short"]
    assert (long["views"], shorts["views"]) == (28_000, 140_000)
    assert (long["low"], long["high"]) == (pytest.approx(56), pytest.approx(98))
    assert (shorts["low"], shorts["high"]) == (pytest.approx(2.8), pytest.approx(8.4))
    assert long["source"] == "typed" and long["currency"] == "USD"
    assert card["total"] == {
        "kind": "estimate",
        "low": pytest.approx(58.8),
        "high": pytest.approx(106.4),
        "currency": "USD",
    }
    assert card["monetized"] is None  # never claimed either way


def test_no_total_when_a_format_with_views_has_no_rpm(db):
    channel, account = db.channel()
    db.views(account, 28)
    db.views(account, 28, format="short")
    db.rpm(channel, video=("1", "2"))
    (card,) = db.build()
    assert lines(card)["video"]["low"] is not None and lines(card)["short"]["low"] is None
    assert card["total"] is None


def test_another_channels_real_rpm_beats_a_typed_one_and_is_named(db):
    _, paid = db.channel("Paid", scope=ALL_SCOPES)
    channel, account = db.channel("New")
    db.views(paid, 84, views=1000)
    db.revenue(paid, 84, 2.0)
    db.views(account, 28)
    db.views(account, 28, format="short")
    db.rpm(channel, video=("9", "9"), short=("1", "1"))
    card = db.build(channel_id=channel)[0]
    long, shorts = lines(card)["video"], lines(card)["short"]
    assert (long["source"], long["source_name"]) == ("channel", "Paid")
    assert (long["rpm_low"], long["rpm_high"]) == (pytest.approx(2), pytest.approx(2))
    assert shorts["source"] == "typed"  # the other channel has no Shorts revenue


def test_currencies_are_never_added(db):
    _, paid = db.channel("Paid", scope=ALL_SCOPES)
    channel, account = db.channel("New")
    db.views(paid, 84, views=1000)
    db.revenue(paid, 84, 2.0)
    db.views(account, 28)
    db.views(account, 28, format="short")
    db.rpm(channel, "EUR", short=("1", "1"))
    card = db.build(channel_id=channel)[0]
    assert {line["currency"] for line in card["lines"]} == {"USD", "EUR"}
    assert card["total"] is None


@pytest.mark.parametrize(("views", "weeks"), [(100, 84), (1000, 21)])
def test_no_rpm_is_lent_from_too_little_data(db, views, weeks):
    _, paid = db.channel("Paid", scope=ALL_SCOPES)
    channel, account = db.channel("New")
    db.views(paid, weeks, views=views)
    db.revenue(paid, weeks, 2.0)
    db.views(account, 28)
    assert lines(db.build(channel_id=channel)[0])["video"]["source"] is None


def test_weeks_without_revenue_lend_no_rpm(db):
    _, paid = db.channel("Paid", scope=ALL_SCOPES)
    channel, account = db.channel("New")
    db.views(paid, 84, views=1000)
    db.revenue(paid, 7, 2.0)  # one paid week, the others at nothing
    db.revenue(paid, 84, 0.0, late=7)
    db.views(account, 28)
    assert lines(db.build(channel_id=channel)[0])["video"]["source"] is None


def test_a_channel_that_is_off_lends_no_rpm(db):
    paid_channel, paid = db.channel("Paid", scope=ALL_SCOPES)
    channel, account = db.channel("New")
    db.views(paid, 84, views=1000)
    db.revenue(paid, 84, 2.0)
    db.views(account, 28)
    db.run("UPDATE channels SET off_at = now() WHERE id = %s", paid_channel)
    assert lines(db.build(channel_id=channel)[0])["video"]["source"] is None


# --- real revenue ------------------------------------------------------------------------


def test_real_revenue_stops_at_the_last_day_google_sent(db):
    channel, account = db.channel(scope=ALL_SCOPES)
    db.views(account, 90, views=200)
    db.views(account, 90, format="short", views=10)
    db.revenue(account, 90, 1.0, late=3)
    db.revenue(account, 90, 0.0, format="short", late=3)
    db.rpm(channel, video=("50", "60"))
    (card,) = db.build()
    long, shorts = lines(card)["video"], lines(card)["short"]
    assert card["through"] == day(3) and card["monetized"] is True
    assert long["source"] == "google" and long["revenue"] == pytest.approx(25)
    assert long["views"] == 25 * 200  # only the views of days with revenue
    assert long["rpm_low"] == pytest.approx(5) and long["low"] is None
    assert shorts["revenue"] == 0 and shorts["rpm_low"] is None  # 250 views: too few
    assert card["total"] == {"kind": "real", "revenue": pytest.approx(25), "currency": "USD"}


def test_revenue_without_the_split_is_one_line(db):
    _, account = db.channel(scope=ALL_SCOPES)
    db.views(account, 28, views=1000)
    db.revenue(account, 28, 2.0, format="all")
    (card,) = db.build()
    (line,) = card["lines"]
    assert line["format"] == "all" and line["revenue"] == pytest.approx(56)


# --- channel off, feature off ------------------------------------------------------------


def test_a_channel_that_is_off_keeps_its_figures_without_date_and_leaves_overview(db):
    channel, account = db.channel(subscribers=990)
    db.views(account, 100, minutes=1200, gained=1)
    db.run(
        "INSERT INTO money_syncs (account_id, tried_at, watch_minutes, short_views) "
        "VALUES (%s, now(), 234000, 0)",
        account,
    )
    assert db.build()[0]["partner"]["tiers"][1]["date"]
    db.run("UPDATE channels SET off_at = now() WHERE id = %s", channel)
    assert db.build() == []
    (card,) = db.build(channel_id=channel)
    assert card["off"] and card["lines"]
    assert all(tier["date"] is None for tier in card["partner"]["tiers"])


def test_money_turned_off_for_a_channel(db):
    channel, account = db.channel()
    db.views(account, 28)
    db.run("INSERT INTO channel_features VALUES (%s, 'money', false)", channel)
    assert db.build() == []
    (card,) = db.build(channel_id=channel)
    assert card["state"] == "feature_off" and card["lines"] == [] and card["partner"] is None


def test_states_without_figures(db):
    db.channel("Unconnected", scope=None)
    db.channel("Waiting")
    assert [card["state"] for card in db.build()] == ["connect", "waiting"]
    assert db.build()[0]["partner"]["tiers"][0]["goals"]["hours"]["value"] is None


# --- Partner Program ---------------------------------------------------------------------


def progress(db, account, *, today=TODAY, forecast=True):
    conn = database.connect()
    try:
        return partner.progress(conn, [account], today, END, forecast=forecast)
    finally:
        conn.close()


def watched(db, account, hours, shorts=0):
    db.run(
        "INSERT INTO money_syncs (account_id, tried_at, watch_minutes, short_views) "
        "VALUES (%s, now(), %s, %s) "
        "ON CONFLICT (account_id) DO UPDATE SET tried_at = excluded.tried_at, "
        "watch_minutes = excluded.watch_minutes, short_views = excluded.short_views",
        account,
        hours * 60,
        shorts,
    )


def test_thresholds_and_the_change_of_february_2027(db):
    _, account = db.channel(subscribers=1000)
    watched(db, account, 5000)
    early, full = progress(db, account)["tiers"]
    assert early["goals"]["subscribers"]["target"] == 500
    assert early["goals"]["uploads"] == {"value": 0, "target": 3}
    assert full["goals"]["hours"] == {"value": 5000, "target": 4000} and full["reached"]
    assert progress(db, account)["change"]["hours"] == 8000
    later = progress(db, account, today=date(2027, 2, 1))
    assert later["tiers"][1]["goals"]["hours"]["target"] == 8000
    assert not later["tiers"][1]["reached"] and later["change"] is None


def test_shorts_views_are_the_other_way_in(db):
    _, account = db.channel(subscribers=1000)
    watched(db, account, 0, shorts=10_000_000)
    assert progress(db, account)["tiers"][1]["reached"]


def test_a_date_needs_history_and_real_growth(db):
    _, account = db.channel(subscribers=900)
    watched(db, account, 3900)
    db.views(account, 40, minutes=1800, gained=2)
    assert progress(db, account)["tiers"][1]["date"] is None  # 40 days of history
    db.views(account, 100, minutes=1800, gained=2, skip=40)
    # 100 subscribers at 2 a day: 50 days, after the change, so 8,000 hours are needed:
    # 30 hours a day, less the old days leaving, get there within the year.
    assert progress(db, account)["tiers"][1]["date"] == "2027-07-25"
    assert progress(db, account, forecast=False)["tiers"][1]["date"] is None


def test_a_date_before_the_change_uses_today_thresholds(db):
    _, account = db.channel(subscribers=990)
    watched(db, account, 3990)
    db.views(account, 100, minutes=1200, gained=2)
    assert progress(db, account)["tiers"][1]["date"] == "2026-12-29"


@pytest.mark.parametrize(("gained", "minutes"), [(0, 1200), (2, 1)])
def test_no_date_without_growth_or_when_it_is_years_away(db, gained, minutes):
    _, account = db.channel(subscribers=100)
    watched(db, account, 100)
    db.views(account, 100, minutes=minutes, gained=gained)
    assert progress(db, account)["tiers"][1]["date"] is None


# --- the typed RPM, through the API ------------------------------------------------------


def test_rpm_is_saved_with_a_decimal_comma_and_cleared(client, db):
    channel, _ = db.channel()
    body = {"currency": "EUR", "video": {"low": "1,5", "high": "2"}}
    saved = client.put(f"/api/channels/{channel}/rpm", json=body).json()
    assert saved == {"currency": "EUR", "video": {"low": 1.5, "high": 2.0}, "short": None}
    assert client.get(f"/api/channels/{channel}/rpm").json() == saved
    cleared = client.put(f"/api/channels/{channel}/rpm", json={"currency": "USD"}).json()
    assert cleared["video"] is None


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"video": {"low": "3", "high": "2"}}, "video_high"),
        ({"video": {"low": "0", "high": "2"}}, "video_low"),
        ({"short": {"low": "1", "high": ""}}, "short_high"),
        ({"short": {"low": "nan", "high": "2"}}, "short_low"),
        ({"short": {"low": "-1", "high": "2"}}, "short_low"),
        ({"short": {"low": "1", "high": "5000"}}, "short_high"),
        ({"currency": "XXX"}, "currency"),
    ],
)
def test_rpm_is_validated(client, db, body, field):
    channel, _ = db.channel()
    response = client.put(f"/api/channels/{channel}/rpm", json=body)
    assert response.status_code == 422 and response.json()["detail"]["field"] == field
    assert db.rows("SELECT * FROM channel_rpm") == []


def test_rpm_and_revenue_access_refuse_another_web_page(client, db):
    channel, _ = db.channel()
    for method, path in (("put", "rpm"), ("post", "revenue/connect")):
        response = client.request(
            method,
            f"/api/channels/{channel}/{path}",
            json={},
            headers={"origin": "https://evil.example"},
        )
        assert response.status_code == 403


# --- the optional Google scope ------------------------------------------------------------


class MoneyGoogle(FakeGoogle):
    def __init__(self):
        super().__init__()
        self.revenue_rows = [[day(3), "VIDEO_ON_DEMAND", 12.34], [day(3), "shorts", 0.5]]
        self.total_rows = [[day(3), 12.84]]
        self.revenue_error: int | None = None
        self.no_split = False
        self.revenue_queries: list[dict] = []

    def __call__(self, method, url, **kwargs) -> bytes:
        query = parse_qs(urlparse(url).query)
        metrics = query.get("metrics", [""])[0]
        if metrics == "estimatedRevenue":
            self.revenue_queries.append(query)
            if self.revenue_error:
                reason = "Forbidden" if self.revenue_error == 403 else "quota exceeded"
                raise google.GoogleError(f"Google error: {reason}", self.revenue_error)
            split = query["dimensions"] == ["day,creatorContentType"]
            if split and self.no_split:
                raise google.GoogleError("Google error 400: not supported", 400)
            return json.dumps({"rows": self.revenue_rows if split else self.total_rows}).encode()
        if metrics == "estimatedMinutesWatched,engagedViews":
            rows = [[day(1), "videoOnDemand", 600, 9], [day(1), "shorts", 900, 70]]
            return json.dumps({"rows": rows}).encode()
        return super().__call__(method, url, **kwargs)


@pytest.fixture
def fake(monkeypatch):
    fake = MoneyGoogle()
    monkeypatch.setattr(google, "send", fake)
    return fake


def scopes_asked(url: str) -> list[str]:
    return parse_qs(urlparse(url).query)["scope"][0].split()


def revenue_sign_in(client, channel) -> str:
    url = client.post(f"/api/channels/{channel}/revenue/connect").json()["url"]
    assert scopes_asked(url) == ALL_SCOPES.split()
    state = parse_qs(urlparse(url).query)["state"][0]
    response = client.get("/api/google/callback", params={"state": state, "code": "good-code"})
    return response.headers["location"]


def connection(db) -> dict:
    (row,) = db.rows("SELECT * FROM google_connections")
    return dict(row)


def test_an_ordinary_connection_never_asks_for_revenue(client, db, fake, tmp_path):
    channel, _ = seed(tmp_path)
    url = client.post(f"/api/channels/{channel}/google/connect").json()["url"]
    assert scopes_asked(url) == list(google.SCOPES)
    sign_in(client, channel)
    client.post("/api/videos/refresh")
    assert fake.revenue_queries == [] and db.rows("SELECT * FROM revenue_days") == []
    assert db.build()[0]["access"] == "off"


def test_revenue_is_refused_before_google_is_connected(client, tmp_path):
    channel, _ = seed(tmp_path)
    assert client.post(f"/api/channels/{channel}/revenue/connect").status_code == 400


def test_granting_revenue_fetches_it_and_keeps_the_connection_state(client, db, fake, tmp_path):
    channel, account = seed(tmp_path)
    sign_in(client, channel)
    before = connection(db)
    fake.scope = ALL_SCOPES
    assert revenue_sign_in(client, channel) == f"/#/channels/{channel}?tab=money&revenue=connected"
    after = connection(db)
    assert after["scope"] == ALL_SCOPES
    for kept in ("studio_synced_at", "reporting_job_id", "reach_after", "connected_at"):
        assert after[kept] == before[kept]
    assert fake.revenue_queries == []
    assert after["revenue_sync_at"] is not None
    worker_tick(tmp_path)
    assert connection(db)["revenue_sync_at"] is None
    assert fake.revenue_queries[0]["currency"] == ["USD"]
    assert {(r["format"], r["revenue"]) for r in db.rows("SELECT * FROM revenue_days")} == {
        ("video", 12.34),
        ("short", 0.5),
    }
    (sync,) = db.rows("SELECT * FROM money_syncs")
    assert (sync["watch_minutes"], sync["short_views"]) == (600, 70)
    assert db.build()[0]["access"] == "on"


@pytest.mark.parametrize("what", ["revenue", "base", "owner"])
def test_a_sign_in_without_all_it_needs_changes_nothing(client, db, fake, tmp_path, what):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    before = connection(db)
    fake.calls.clear()
    outcome = "declined"
    if what == "base":
        fake.scope = google.REVENUE_SCOPE
    if what == "owner":
        fake.scope, fake.owned, outcome = ALL_SCOPES, "UC" + "z" * 22, "wrong_channel"
    assert revenue_sign_in(client, channel).endswith(f"revenue={outcome}")
    assert connection(db) == before
    assert db.rows("SELECT * FROM revenue_access") == []
    assert ("POST", "revoke") not in fake.calls  # it would drop the working connection too


def test_saying_no_on_google_comes_back_to_the_money_tab(client, db, tmp_path, fake):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    url = client.post(f"/api/channels/{channel}/revenue/connect").json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    response = client.get("/api/google/callback", params={"state": state, "error": "access_denied"})
    assert response.headers["location"] == f"/#/channels/{channel}?tab=money&revenue=blocked"


def test_reconnecting_asks_for_revenue_again_and_a_lost_scope_shows(client, db, fake, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    fake.scope = ALL_SCOPES
    revenue_sign_in(client, channel)
    url = client.post(f"/api/channels/{channel}/google/connect").json()["url"]
    assert google.REVENUE_SCOPE in scopes_asked(url)
    fake.scope = SCOPE  # the box was unticked
    sign_in(client, channel)
    assert db.build()[0]["access"] == "lost"


def test_disconnecting_forgets_revenue(client, db, fake, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    fake.scope = ALL_SCOPES
    revenue_sign_in(client, channel)
    client.delete(f"/api/channels/{channel}/google")
    for table in ("revenue_access", "revenue_days", "money_syncs"):
        assert db.rows(f"SELECT * FROM {table}") == []


def sync(db, tmp_path) -> list[str]:
    conn = database.connect()
    try:
        return money.sync_all(conn, settings_for(tmp_path), force=True)
    finally:
        conn.close()


@pytest.fixture
def granted(client, db, fake, tmp_path):
    channel, _ = seed(tmp_path)
    sign_in(client, channel)
    fake.scope = ALL_SCOPES
    revenue_sign_in(client, channel)
    worker_tick(tmp_path)
    return channel


def test_a_channel_outside_the_program_is_a_state_not_a_failure(db, fake, tmp_path, granted):
    db.run("DELETE FROM revenue_days")
    fake.revenue_error = 403
    assert sync(db, tmp_path) == []
    (state,) = db.rows("SELECT * FROM money_syncs")
    assert state["refused"] == 1 and "Partner Program" in state["revenue_error"]
    assert connection(db)["needs_reconnect"] == 0
    assert db.rows("SELECT * FROM revenue_days") == []  # no zero is invented


def test_an_empty_or_failed_answer_keeps_what_was_stored(db, fake, tmp_path, granted):
    fake.revenue_rows = []
    assert sync(db, tmp_path) == []
    (state,) = db.rows("SELECT * FROM money_syncs")
    assert state["revenue_error"] == "Google has sent no revenue yet."
    fake.revenue_error = 500
    assert sync(db, tmp_path) == ["Google did not send revenue."]
    assert len(db.rows("SELECT * FROM revenue_days")) == 2


def test_another_403_says_nothing_about_the_program(db, fake, tmp_path, granted, monkeypatch):
    def quota(*args):
        raise google.GoogleError("Google error 403: quota exceeded", 403)

    monkeypatch.setattr(money, "fetch_revenue", quota)
    assert sync(db, tmp_path) == ["Google did not send revenue."]
    assert db.rows("SELECT refused FROM money_syncs")[0]["refused"] == 0


def test_failed_watch_hours_are_said(db, fake, tmp_path, granted, monkeypatch):
    def failing(*args):
        raise google.GoogleError("Google error 500: no", 500)

    monkeypatch.setattr(money, "fetch_watch", failing)
    assert sync(db, tmp_path) == ["Google did not send watch hours."]
    assert db.build()[0]["error"] == "Google did not send watch hours."


def test_without_the_split_google_gives_the_total(db, fake, tmp_path, granted):
    db.run("DELETE FROM revenue_days")
    fake.no_split = True
    assert sync(db, tmp_path) == []
    (row,) = db.rows("SELECT * FROM revenue_days")
    assert (row["format"], row["revenue"]) == ("all", 12.84)


def test_revenue_never_reaches_the_logs(db, fake, tmp_path, granted, caplog):
    fake.revenue_error = 500
    with caplog.at_level(logging.DEBUG):
        sync(db, tmp_path)
    assert "12.34" not in caplog.text


def test_money_off_or_studio_off_asks_google_nothing(db, fake, tmp_path, granted):
    for feature in ("money", "studio_metrics"):
        db.run("INSERT INTO channel_features VALUES (%s, %s, false)", granted, feature)
        fake.calls.clear()
        assert sync(db, tmp_path) == [] and fake.calls == []
        db.run("DELETE FROM channel_features")
