"""The release calendar: scheduled videos read with the owner's sign-in, kept apart."""

import json
from datetime import UTC, datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import database
import pytest
from test_studio import FakeGoogle, rows, seed, settings_for, sign_in

from viewflare.app import create_app
from viewflare.content import releases, schedule, videos
from viewflare.core.db import connect
from viewflare.platforms import google

SECRET = "Unreleased finale"


def stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def later(**delta) -> str:
    return stamp(datetime.now(UTC) + timedelta(**delta))


class FakeUploads(FakeGoogle):
    """Google, with the owner's uploads: `mine` is id -> (title, privacy, publishAt)."""

    def __init__(self):
        super().__init__()
        self.details = {"contentDetails": {"relatedPlaylists": {"uploads": "UUmine"}}}
        self.mine: dict[str, tuple[str, str, str | None]] = {}
        self.page_size = 50
        self.uploads_error: Exception | None = None

    def __call__(self, method, url, *, token=None, form=None, body=None) -> bytes:
        query = parse_qs(urlparse(url).query)
        if url.startswith(google.PLAYLIST_ITEMS_URL):
            assert token and method == "GET"
            self.calls.append((method, "playlistItems"))
            if self.uploads_error:
                raise self.uploads_error
            ids = list(self.mine)
            start = int(query.get("pageToken", ["0"])[0])
            page = {
                "items": [
                    {
                        "contentDetails": {"videoId": video},
                        "status": {"privacyStatus": self.mine[video][1]},
                    }
                    for video in ids[start : start + self.page_size]
                ]
            }
            if start + self.page_size < len(ids):
                page["nextPageToken"] = str(start + self.page_size)
            return json.dumps(page).encode()
        if url.startswith(google.VIDEOS_URL):
            assert token and method == "GET"
            self.calls.append((method, "videos"))
            items = []
            for video in query["id"][0].split(","):
                if video not in self.mine:
                    continue
                title, privacy, publish_at = self.mine[video]
                status = {"privacyStatus": privacy}
                if publish_at:
                    status["publishAt"] = publish_at
                items.append(
                    {
                        "id": video,
                        "snippet": {"title": title},
                        "status": status,
                        "contentDetails": {"duration": "PT1M5S"},
                    }
                )
            return json.dumps({"items": items}).encode()
        return super().__call__(method, url, token=token, form=form, body=body)

    def data_calls(self) -> int:
        return sum(name in ("playlistItems", "videos") for _, name in self.calls)


@pytest.fixture
def uploads(monkeypatch):
    fake = FakeUploads()
    fake.mine = {
        "next": (SECRET, "private", later(days=3)),
        "draft": ("Never scheduled", "private", None),
        "v1": ("Video v1", "public", None),
    }
    monkeypatch.setattr(google, "send", fake)
    return fake


@pytest.fixture
def connected(tmp_path, uploads):
    """A connected channel: (client, channel_id). The sign-in reads the schedule once."""
    from fastapi.testclient import TestClient

    with TestClient(
        create_app(settings_for(tmp_path)), base_url="http://localhost", follow_redirects=False
    ) as client:
        channel, _ = seed(tmp_path)
        sign_in(client, channel)
        yield client, channel


def sync(tmp_path) -> list[str]:
    conn = connect(database.URL)
    try:
        return schedule.sync_all(conn, settings_for(tmp_path))
    finally:
        conn.close()


def stored(tmp_path) -> dict[str, str]:
    found = rows(tmp_path, "SELECT platform_id, publish_at FROM scheduled_videos")
    return {row["platform_id"]: row["publish_at"] for row in found}


def calendar(client, **filters) -> dict:
    """The calendar around today."""
    start = datetime.now(UTC) - timedelta(days=50)
    params = {"start": stamp(start), "end": stamp(start + timedelta(days=60))} | filters
    response = client.get("/api/calendar", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def scheduled(data: dict) -> list[dict]:
    return [release for release in data["releases"] if release["scheduled"]]


def test_only_scheduled_videos_are_stored(connected, tmp_path, uploads):
    client, _ = connected

    assert stored(tmp_path) == {"next": uploads.mine["next"][2]}
    [release] = scheduled(calendar(client))
    assert release["title"] == SECRET
    assert release["id"] is None
    assert release["duration_seconds"] == 65
    text = json.dumps([dict(row) for row in rows(tmp_path, "SELECT * FROM scheduled_videos")])
    assert "Never scheduled" not in text


def test_each_call_is_counted_and_the_playlist_is_asked_once(connected, tmp_path, uploads):
    def used():
        conn = connect(database.URL)
        try:
            return videos.quota_used(conn)
        finally:
            conn.close()

    before, seen = used(), uploads.data_calls()
    uploads.calls.clear()

    assert sync(tmp_path) == []

    assert uploads.data_calls() == 2 and ("GET", "channels") not in uploads.calls
    assert used() - before == 2 and seen == 2


def test_nothing_private_costs_one_call(connected, tmp_path, uploads):
    uploads.mine = {"v1": ("Video v1", "public", None)}
    sync(tmp_path)  # the video known from before is asked again, then forgotten
    uploads.calls.clear()

    sync(tmp_path)

    assert uploads.calls == [("GET", "playlistItems")]
    assert stored(tmp_path) == {}


def test_a_rescheduled_video_moves_without_a_duplicate(connected, tmp_path, uploads):
    uploads.mine["next"] = (SECRET, "private", later(days=9))

    sync(tmp_path)

    assert stored(tmp_path) == {"next": uploads.mine["next"][2]}


def test_an_unscheduled_or_deleted_video_goes(connected, tmp_path, uploads):
    uploads.mine["next"] = (SECRET, "private", None)
    sync(tmp_path)
    assert stored(tmp_path) == {}

    uploads.mine["next"] = (SECRET, "private", later(days=1))
    sync(tmp_path)
    del uploads.mine["next"]
    sync(tmp_path)
    assert stored(tmp_path) == {}


def test_a_published_video_is_listed_once(connected, tmp_path, uploads):
    client, _ = connected
    conn = connect(database.URL)
    with conn.transaction():  # the public refresh saw it before the schedule did
        conn.execute(
            "INSERT INTO videos (account_id, platform_id, title, published_at, synced_at) "
            "SELECT id, 'next', %s, %s, %s FROM accounts",
            (SECRET, later(minutes=-1), later()),
        )
    conn.close()

    listed = [r for r in calendar(client)["releases"] if r["title"] == SECRET]
    assert [r["scheduled"] for r in listed] == [False]

    uploads.mine["next"] = (SECRET, "public", None)
    sync(tmp_path)
    assert stored(tmp_path) == {}


def test_uploads_are_read_further_only_while_private_ones_remain(connected, tmp_path, uploads):
    uploads.page_size = 1
    uploads.mine = {f"p{i}": ("Batch", "private", later(days=i + 1)) for i in range(6)}
    uploads.calls.clear()

    sync(tmp_path)

    assert uploads.calls.count(("GET", "playlistItems")) == schedule.MAX_PAGES
    assert set(stored(tmp_path)) == {"p0", "p1", "p2", "p3"}

    # One already known is still asked about, far down the list as it now is.
    uploads.mine = {"new": ("Out", "public", None)} | uploads.mine
    sync(tmp_path)
    assert set(stored(tmp_path)) == {"p0", "p1", "p2", "p3"}


def test_no_other_page_counts_or_names_a_scheduled_video(connected, tmp_path, uploads):
    client, channel = connected
    uploads.mine = {}
    sync(tmp_path)

    def pages():
        listed = client.get("/api/videos").json()
        overview = client.get("/api/overview").json()
        return {
            "videos": [listed[k] for k in ("videos", "total", "chips", "channels")],
            "overview": [overview[k] for k in overview if k != "auto_refresh"],
        } | {
            path: client.get(f"/api/{path}").json()
            for path in (
                "growth",
                "insights",
                "changes",
                "traffic",
                "comments",
                "search-terms",
                "filter-channels",
                "inbox-counts",
                "channels",
            )
        }

    def without_clock(found):
        # The hour-by-hour figures carry the time they were asked for.
        return json.dumps({k: v for k, v in found.items() if k != "overview"}, sort_keys=True)

    before = pages()
    uploads.mine = {"next": (SECRET, "private", later(days=2))}
    sync(tmp_path)
    after = pages()

    assert SECRET not in json.dumps(after)
    assert without_clock(after) == without_clock(before)
    assert after["overview"] == before["overview"]
    assert rows(tmp_path, "SELECT count(*) AS n FROM videos")[0]["n"] == 2
    assert scheduled(calendar(client))[0]["title"] == SECRET


@pytest.mark.parametrize("switched", ["feature", "network", "archived"])
def test_a_switched_off_calendar_is_neither_read_nor_shown(connected, tmp_path, uploads, switched):
    client, channel = connected
    if switched == "feature":
        client.patch(
            f"/api/channels/{channel}/features", json={"features": {"release_calendar": False}}
        )
    else:
        conn = connect(database.URL)
        with conn.transaction():
            if switched == "network":
                conn.execute(
                    "INSERT INTO app_settings (key, value, updated_at) "
                    "VALUES ('network_off.youtube', '1', now())"
                )
            else:
                conn.execute("UPDATE channels SET archived_at = now()")
        conn.close()
    uploads.calls.clear()

    assert sync(tmp_path) == []

    assert uploads.calls == []
    data = calendar(client)
    assert data["releases"] == [] and data["not_connected"] == []


def test_a_failure_keeps_the_last_list_and_says_so(connected, tmp_path, uploads):
    client, _ = connected
    uploads.uploads_error = google.GoogleError("Google error 500: down", 500)

    assert sync(tmp_path) == ["Google error 500: down"]

    assert list(stored(tmp_path)) == ["next"]
    assert calendar(client)["failed"] == ["Lore"]
    uploads.uploads_error = None
    assert sync(tmp_path) == []
    assert calendar(client)["failed"] == []


def test_a_revoked_connection_asks_to_connect_again(connected, tmp_path, uploads):
    client, _ = connected
    uploads.uploads_error = google.GoogleError("no", 401, "invalid_grant")

    assert "Connect again" in sync(tmp_path)[0]

    assert calendar(client)["not_connected"] == ["Lore"]


def test_nothing_is_called_once_the_budget_is_spent(connected, tmp_path, uploads):
    conn = connect(database.URL)
    videos.record_usage(conn, videos.REFRESH_BUDGET)
    conn.close()
    uploads.calls.clear()

    assert "quota" in sync(tmp_path)[0]

    assert uploads.calls == []


def test_disconnecting_forgets_the_scheduled_videos(connected, tmp_path, uploads):
    client, channel = connected

    client.delete(f"/api/channels/{channel}/google")

    assert stored(tmp_path) == {}
    assert calendar(client)["not_connected"] == ["Lore"]


# --- the calendar itself -----------------------------------------------------------------


@pytest.fixture
def library(tmp_path):
    """Three channels, and `add(channel, when, network)` to publish for one of them."""
    from viewflare.core.db import init_db

    init_db(database.URL)
    conn = connect(database.URL)
    accounts = {}
    with conn.transaction():
        for name in ("Lore", "Raid", "Cast"):
            channel = conn.execute(
                "INSERT INTO channels (name) VALUES (%s) RETURNING id", (name,)
            ).fetchone()[0]
            for network in ("youtube", "tiktok"):
                accounts[name, network] = conn.execute(
                    "INSERT INTO accounts (channel_id, platform, platform_id) VALUES (%s, "
                    "%s, %s) RETURNING id",
                    (channel, network, f"{network}-{name}"),
                ).fetchone()[0]

    def add(name: str, when: str, network: str = "youtube"):
        with conn.transaction():
            conn.execute(
                "INSERT INTO videos (account_id, platform_id, title, published_at, synced_at) "
                "VALUES (%s, %s, %s, %s, %s)",
                (accounts[name, network], f"{name}-{when}", f"{name} {when}", when, when),
            )

    add.conn = conn
    add.accounts = accounts
    yield add
    conn.close()


def month(conn, hours: int, **filters) -> list[dict]:
    """December 2026 as seen from a clock `hours` ahead of UTC."""
    zone = timezone(timedelta(hours=hours))
    start = datetime(2026, 12, 1, tzinfo=zone)
    end = datetime(2027, 1, 1, tzinfo=zone)
    return releases.build(conn, start, end, **filters)["releases"]


@pytest.mark.parametrize("hours", [-12, 0, 14])
def test_a_month_starts_and_ends_at_local_midnight(library, hours):
    midnight = datetime(2026, 12, 1, tzinfo=timezone(timedelta(hours=hours))).astimezone(UTC)
    library("Lore", stamp(midnight - timedelta(seconds=1)))
    library("Raid", stamp(midnight))
    library("Cast", stamp(midnight + timedelta(days=31)))

    assert [r["channel_name"] for r in month(library.conn, hours)] == ["Raid"]


def test_close_releases_of_two_channels_name_each_other(library):
    library("Lore", "2026-12-10T10:00:00Z")
    library("Raid", "2026-12-10T13:00:00Z")  # exactly three hours later
    library("Cast", "2026-12-10T16:00:01Z")  # one second too far
    library("Lore", "2026-12-20T10:00:00Z")
    library("Lore", "2026-12-20T11:00:00Z")  # a channel is not close to itself
    library("Raid", "2026-12-20T10:00:00Z", "tiktok")  # another network

    found = {(r["channel_name"], r["at"]): r["close_to"] for r in month(library.conn, 0)}

    assert found["Lore", "2026-12-10T10:00:00Z"] == ["Raid"]
    assert found["Raid", "2026-12-10T13:00:00Z"] == ["Lore"]
    assert [names for (_, at), names in found.items() if at > "2026-12-10T14"] == [[]] * 4


def test_filters_keep_the_names_of_the_others_and_closeness_crosses_the_month(library):
    library("Lore", "2026-12-01T00:30:00Z")
    library("Raid", "2026-11-30T23:30:00Z")
    lore = library.conn.execute("SELECT id FROM channels WHERE name = 'Lore'").fetchone()["id"]

    [only] = month(library.conn, 0, channel_id=lore)

    assert only["close_to"] == ["Raid"]
    assert month(library.conn, 0, network="tiktok") == []


def test_a_published_release_has_its_views_and_a_scheduled_one_has_none(library):
    library("Lore", "2026-12-10T10:00:00Z")
    library("Raid", "2026-12-11T10:00:00Z")
    with library.conn.transaction():
        library.conn.execute("UPDATE videos SET views = 1234 WHERE title LIKE 'Lore%'")
        library.conn.execute(
            "INSERT INTO scheduled_videos (account_id, platform_id, title, publish_at) "
            "VALUES (%s, 'soon', 'Soon', '2026-12-12T10:00:00Z')",
            (library.accounts["Cast", "youtube"],),
        )
    now = datetime(2026, 12, 11, 12, tzinfo=UTC)
    start = datetime(2026, 12, 1, tzinfo=UTC)
    listed = releases.build(library.conn, start, start + timedelta(days=31), now=now)["releases"]
    assert [release["views"] for release in listed] == [1234, None, None]


def test_a_channel_that_is_off_is_listed_but_not_compared(library):
    library("Lore", "2026-12-10T10:00:00Z")
    library("Raid", "2026-12-10T11:00:00Z")
    with library.conn.transaction():
        library.conn.execute("UPDATE channels SET off_at = now() WHERE name = 'Raid'")

    assert [r["close_to"] for r in month(library.conn, 0)] == [[], []]


def test_a_scheduled_video_long_past_its_time_is_not_shown(library):
    with library.conn.transaction():
        library.conn.execute(
            "INSERT INTO scheduled_videos (account_id, platform_id, title, publish_at) "
            "VALUES (%s, 's', 'Due', '2026-12-10T10:00:00Z')",
            (library.accounts["Lore", "youtube"],),
        )
    zone = (datetime(2026, 12, 1, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC))

    def shown(now: datetime) -> int:
        return len(releases.build(library.conn, *zone, now=now)["releases"])

    assert shown(datetime(2026, 12, 10, 12, tzinfo=UTC)) == 1
    assert shown(datetime(2026, 12, 11, tzinfo=UTC)) == 0


@pytest.mark.parametrize(
    "start, end",
    [
        ("2026-12-01T00:00:00", "2026-12-31T00:00:00Z"),  # no time zone
        ("2026-12-01T00:00:00Z", "2026-12-01T00:00:00Z"),
        ("2026-01-01T00:00:00Z", "2026-12-31T00:00:00Z"),
    ],
)
def test_the_range_is_checked(tmp_path, start, end):
    from fastapi.testclient import TestClient

    with TestClient(create_app(settings_for(tmp_path)), base_url="http://localhost") as client:
        response = client.get("/api/calendar", params={"start": start, "end": end})

    assert response.status_code == 422
