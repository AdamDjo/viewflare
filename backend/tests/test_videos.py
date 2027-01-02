import contextlib
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlparse

import database
import pytest
from fastapi.testclient import TestClient

from viewflare.app import create_app
from viewflare.content import videos
from viewflare.core.config import Settings
from viewflare.core.db import update_lock
from viewflare.platforms import youtube

LORE = "UC" + "a" * 22
RAID = "UC" + "b" * 22


def video_item(video_id: str, published: str, duration: str = "PT10M", **stats: str) -> dict:
    return {
        "id": video_id,
        "contentDetails": {"duration": duration},
        "snippet": {
            "title": f"Video {video_id}",
            "publishedAt": published,
            "thumbnails": {"medium": {"url": f"https://i.ytimg.example/{video_id}.jpg"}},
        },
        "statistics": stats,
    }


class FakeYouTube:
    """A fake YouTube Data API: channels map to their uploads, in pages of `page_size`."""

    def __init__(self, uploads: dict[str, list[dict]], page_size: int = 50):
        self.uploads = uploads
        self.page_size = page_size
        self.calls: list[str] = []
        self.missing: set[str] = set()  # videos listed in the playlist but private
        self.failing: set[str] = set()  # channels whose calls fail

    def __call__(self, url: str, api_key: str) -> dict:
        assert api_key == "test-key"
        assert api_key not in url
        parsed = urlparse(url)
        query = {key: values[0] for key, values in parse_qs(parsed.query).items()}
        endpoint = parsed.path.rsplit("/", 1)[-1]
        self.calls.append(endpoint)

        if endpoint == "channels":
            return {
                "items": [
                    {
                        "id": channel,
                        "contentDetails": {"relatedPlaylists": {"uploads": "UU" + channel[2:]}},
                    }
                    for channel in query["id"].split(",")
                    if channel in self.uploads
                ]
            }

        if endpoint == "playlistItems":
            channel = "UC" + query["playlistId"][2:]
            if channel in self.failing:
                raise youtube.YouTubeError("YouTube API error 500: Backend Error")
            assert int(query["maxResults"]) <= 50
            start = int(query.get("pageToken", 0))
            items = self.uploads[channel][start : start + self.page_size]
            page = {"items": [{"contentDetails": {"videoId": v["id"]}} for v in items]}
            if start + self.page_size < len(self.uploads[channel]):
                page["nextPageToken"] = str(start + self.page_size)
            return page

        if endpoint == "commentThreads":
            return {"items": []}  # no comments: other tests cover them (test_comments.py)

        assert endpoint == "videos"
        ids = query["id"].split(",")
        assert len(ids) <= 50
        known = {v["id"]: v for items in self.uploads.values() for v in items}
        return {"items": [known[i] for i in ids if i in known and i not in self.missing]}


@pytest.fixture
def fake_youtube(monkeypatch):
    fake = FakeYouTube(
        {
            LORE: [
                video_item(
                    "lore2",
                    "2026-11-20T18:00:00Z",
                    viewCount="1500",
                    likeCount="90",
                    commentCount="12",
                ),
                video_item("lore1", "2026-10-01T18:00:00Z", viewCount="800", commentCount="3"),
                video_item("lore3", "2026-12-01T18:00:00Z", viewCount="40", likeCount="5"),
            ],
            RAID: [
                video_item(
                    "raid1", "2026-11-25T12:00:00Z", viewCount="10", likeCount="1", commentCount="0"
                )
            ],
        }
    )
    monkeypatch.setattr(youtube, "get_json", fake)
    return fake


def make_client(tmp_path, api_key: str = "test-key") -> TestClient:
    return TestClient(
        create_app(Settings(database_url=database.URL, data_dir=tmp_path, youtube_api_key=api_key)),
        base_url="http://localhost",
    )


def add_channel(tmp_path, name: str, platform_id: str | None, *, archived: bool = False) -> int:
    """Insert a channel with one YouTube account straight into the database."""
    conn = database.connect()
    with conn.transaction():
        channel_id = conn.execute(
            "INSERT INTO channels (name, archived_at) VALUES (%s, %s) RETURNING id",
            (name, "2026-01-01" if archived else None),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO accounts (channel_id, platform, platform_id, handle) "
            "VALUES (%s, 'youtube', %s, %s)",
            (channel_id, platform_id, f"@{name.lower()}"),
        )
    conn.close()
    return channel_id


def ids(body: dict) -> list[str]:
    return [video["platform_id"] for video in body["videos"]]


def test_the_uploads_list_is_read_page_by_page(fake_youtube):
    fake_youtube.page_size = 2
    first, token = youtube.fetch_uploads_page("UU" + LORE[2:], "test-key")
    second, end = youtube.fetch_uploads_page("UU" + LORE[2:], "test-key", token)

    assert (first + second, end) == (["lore2", "lore1", "lore3"], None)


def test_fetch_videos_keeps_hidden_counts_empty(fake_youtube):
    by_id = youtube.fetch_videos(["lore1", "lore2", "lore3"], "test-key")

    assert by_id["lore2"].views == 1500
    assert by_id["lore2"].likes == 90
    assert by_id["lore2"].comments == 12
    assert by_id["lore1"].likes is None  # likes hidden
    assert by_id["lore3"].comments is None  # comments turned off
    assert by_id["lore2"].thumbnail_url == "https://i.ytimg.example/lore2.jpg"


def test_fetch_videos_skips_private_videos(fake_youtube):
    fake_youtube.missing = {"lore1"}
    assert list(youtube.fetch_videos(["lore3", "lore1"], "test-key")) == ["lore3"]


def test_a_reply_without_the_uploads_list_keeps_the_videos(tmp_path, monkeypatch):
    monkeypatch.setattr(youtube, "get_json", lambda url, api_key: {"items": [{"id": LORE}]})
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        body = client.post("/api/videos/refresh").json()

    error = body["channels"][0]["accounts"][0]["videos_error"]
    assert error == "YouTube did not say where this channel's videos are."


def test_a_vanished_channel_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(youtube, "get_json", FakeYouTube({}))
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        body = client.post("/api/videos/refresh").json()

    error = body["channels"][0]["accounts"][0]["videos_error"]
    assert error == "This YouTube channel no longer exists."


def test_videos_list_is_empty_and_free_before_a_refresh(tmp_path, fake_youtube):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        body = client.get("/api/videos").json()

    assert fake_youtube.calls == []
    assert body["quota"] == {"used": 0, "limit": videos.DAILY_QUOTA}
    assert body["channels"][0]["name"] == "Lore"
    assert body["channels"][0]["accounts"][0]["video_count"] == 0
    assert body["videos"] == []
    assert body["total"] == 0
    assert body["channels"][0]["accounts"][0]["videos_synced_at"] is None


def test_refresh_lists_videos_per_channel_newest_first(tmp_path, fake_youtube):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        add_channel(tmp_path, "Raid", RAID)
        response = client.post("/api/videos/refresh")
        listed = client.get("/api/videos").json()

    assert response.status_code == 200
    assert response.json() == listed
    lore, raid = listed["channels"]
    assert ids(listed) == ["lore3", "raid1", "lore2", "lore1"]
    assert (listed["total"], listed["page"], listed["per_page"]) == (4, 1, 50)
    assert lore["accounts"][0]["video_count"] == 3
    assert raid["accounts"][0]["video_count"] == 1
    first = listed["videos"][2]
    assert first["title"] == "Video lore2"
    assert (first["channel_id"], first["channel_name"]) == (lore["id"], "Lore")
    assert (first["duration_seconds"], first["is_short"]) == (600, False)
    assert first["published_at"] == "2026-11-20T18:00:00Z"
    assert (first["views"], first["likes"], first["comments"]) == (1500, 90, 12)
    assert first["url"] == "https://www.youtube.com/watch?v=lore2"
    assert lore["accounts"][0]["videos_synced_at"] is not None
    assert lore["accounts"][0]["videos_error"] is None
    # One call for both channels, one uploads page each, one call for the four videos. Then
    # one for each of the two Lore videos that have comments.
    assert listed["quota"]["used"] == 6


def test_refresh_updates_stats_and_drops_removed_videos(tmp_path, fake_youtube):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        client.post("/api/videos/refresh")
        database.let_time_pass()
        fake_youtube.uploads[LORE][0]["statistics"]["viewCount"] = "2000"
        fake_youtube.missing = {"lore1"}
        body = client.post("/api/videos/refresh").json()

    assert ids(body) == ["lore3", "lore2"]
    assert body["videos"][1]["views"] == 2000


def test_refresh_skips_archived_and_pending_accounts(tmp_path, fake_youtube):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        add_channel(tmp_path, "Raid", RAID, archived=True)
        add_channel(tmp_path, "Pending", None)
        body = client.post("/api/videos/refresh").json()

    assert [c["name"] for c in body["channels"]] == ["Lore"]
    assert fake_youtube.calls.count("channels") == 1


def test_one_failing_channel_keeps_its_videos_and_does_not_stop_others(tmp_path, fake_youtube):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        add_channel(tmp_path, "Raid", RAID)
        client.post("/api/videos/refresh")
        database.let_time_pass()
        fake_youtube.failing = {LORE}
        fake_youtube.uploads[RAID].append(video_item("raid2", "2026-12-02T12:00:00Z"))
        body = client.post("/api/videos/refresh").json()

    lore, raid = body["channels"]
    assert lore["accounts"][0]["videos_error"] == "YouTube API error 500: Backend Error"
    assert lore["accounts"][0]["video_count"] == 3
    assert ids(body) == ["raid2", "lore3", "raid1", "lore2", "lore1"]
    assert raid["accounts"][0]["videos_error"] is None


def test_refresh_stops_at_the_daily_budget(tmp_path, fake_youtube):
    """The budget allows the channels and one uploads list: that account fails at its videos,
    the other at its list. Nothing is counted over the budget."""
    with make_client(tmp_path):
        add_channel(tmp_path, "Lore", LORE)
        add_channel(tmp_path, "Raid", RAID)
        conn = database.connect()
        videos.refresh_youtube_videos(conn, "test-key", budget=2)
        accounts = conn.execute(
            "SELECT videos_synced_at, videos_error FROM accounts ORDER BY id"
        ).fetchall()
        assert videos.quota_used(conn) == 2
        conn.close()

    assert [account["videos_synced_at"] for account in accounts] == [None, None]
    assert all("quota is used up" in account["videos_error"] for account in accounts)
    assert fake_youtube.calls == ["channels", "playlistItems"]


def test_refresh_needs_an_api_key(tmp_path, fake_youtube):
    with make_client(tmp_path, api_key="") as client:
        response = client.post("/api/videos/refresh")
    assert response.status_code == 400
    assert "Settings" in response.json()["detail"]["message"]
    assert fake_youtube.calls == []


def test_creating_a_channel_counts_its_quota_unit(tmp_path, monkeypatch):
    reply = {"items": [{"id": LORE, "snippet": {"title": "Lore"}}]}
    monkeypatch.setattr(youtube, "get_json", lambda url, api_key: reply)
    with make_client(tmp_path) as client:
        client.post("/api/channels", json={"youtube_url": "https://www.youtube.com/@lore"})
        assert client.get("/api/videos").json()["quota"]["used"] == 1


def test_moving_an_account_moves_its_videos(tmp_path, fake_youtube):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        other = client.post(
            "/api/channels", json={"name": "Other", "tiktok_url": "https://www.tiktok.com/@other"}
        )
        client.post("/api/videos/refresh")
        client.patch("/api/accounts/1", json={"channel_id": other.json()["id"]})
        body = client.get("/api/videos").json()

    assert [c["name"] for c in body["channels"]] == ["Other"]
    assert {v["channel_name"] for v in body["videos"]} == {"Other"}
    assert body["total"] == 3


def test_quota_day_follows_pacific_time():
    # 07:00 UTC on 5 December is still 4 December in California.
    assert videos.quota_day(datetime(2026, 12, 5, 7, 0, tzinfo=UTC)) == "2026-12-04"
    assert videos.quota_day(datetime(2026, 12, 5, 9, 0, tzinfo=UTC)) == "2026-12-05"


def test_a_second_refresh_is_refused_while_one_runs(tmp_path, fake_youtube):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        with contextlib.closing(database.connect()) as other, update_lock(other) as taken:
            assert taken
            response = client.post("/api/videos/refresh")

    assert response.status_code == 409
    assert "already refreshing" in response.json()["detail"]["message"]
    assert fake_youtube.calls == []


def test_a_channel_that_never_uploaded_has_no_videos(tmp_path, fake_youtube, monkeypatch):
    def no_playlist(url: str, api_key: str) -> dict:
        if "playlistItems" in url:
            raise youtube.YouTubeError("YouTube API error 404: playlistNotFound", 404)
        return fake_youtube(url, api_key)

    monkeypatch.setattr(youtube, "get_json", no_playlist)
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        body = client.post("/api/videos/refresh").json()

    assert body["videos"] == []
    assert body["channels"][0]["accounts"][0]["videos_error"] is None


def test_an_odd_reply_keeps_the_stored_videos(tmp_path, fake_youtube, monkeypatch):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        client.post("/api/videos/refresh")
        database.let_time_pass()
        monkeypatch.setattr(youtube, "get_json", lambda url, api_key: {"items": [{"id": LORE}]})
        body = client.post("/api/videos/refresh").json()

    assert body["total"] == 3
    assert body["channels"][0]["accounts"][0]["videos_error"] is not None


def test_a_malformed_reply_is_recorded_not_a_crash(tmp_path, monkeypatch):
    monkeypatch.setattr(youtube, "get_json", lambda url, api_key: {"items": [{}]})
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        response = client.post("/api/videos/refresh")

    assert response.status_code == 200
    error = response.json()["channels"][0]["accounts"][0]["videos_error"]
    assert error == "YouTube sent a reply ViewFlare does not understand."


def test_videos_without_a_release_date_are_left_out(fake_youtube):
    fake_youtube.uploads[LORE].append(video_item("soon", ""))
    assert youtube.fetch_videos(["soon"], "test-key") == {}


@pytest.mark.parametrize(
    ("text", "seconds"),
    [("PT45S", 45), ("PT3M", 180), ("PT1H2M3S", 3723), ("P1DT1S", 86401), ("P0D", 0)],
)
def test_parse_duration(text, seconds):
    assert youtube.parse_duration(text) == seconds


@pytest.mark.parametrize("text", [None, "", "1:30", "PTxM"])
def test_parse_duration_unreadable(text):
    assert youtube.parse_duration(text) is None


@pytest.fixture
def table(tmp_path, monkeypatch):
    """Two channels with refreshed videos of mixed length, age and stats."""
    recent = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    fake = FakeYouTube(
        {
            LORE: [
                video_item("boss", recent, "PT25M", viewCount="900", likeCount="80"),
                video_item("short", recent, "PT58S", viewCount="5000", likeCount="300"),
                video_item("old", "2020-01-01T00:00:00Z", "PT12M", viewCount="100"),
            ],
            RAID: [video_item("raid_100%", recent, "PT3M", viewCount="20", likeCount="2")],
        }
    )
    monkeypatch.setattr(youtube, "get_json", fake)
    client = make_client(tmp_path)
    with client:
        add_channel(tmp_path, "Lore", LORE)
        add_channel(tmp_path, "Raid", RAID)
        client.post("/api/videos/refresh")
        yield client


def test_filter_by_channel(table):
    assert ids(table.get("/api/videos?channel_id=2").json()) == ["raid_100%"]


def test_search_by_title_matches_literally(table):
    assert ids(table.get("/api/videos", params={"q": "OLD"}).json()) == ["old"]
    # % is a plain character, not a wildcard.
    assert ids(table.get("/api/videos", params={"q": "100%"}).json()) == ["raid_100%"]
    assert ids(table.get("/api/videos", params={"q": "o%d"}).json()) == []


def test_filter_by_period(table):
    body = table.get("/api/videos?period=28d").json()
    assert "old" not in ids(body)
    assert body["total"] == 3


def test_shorts_are_three_minutes_or_less(table):
    shorts = table.get("/api/videos?show=short").json()
    assert sorted(ids(shorts)) == ["raid_100%", "short"]
    assert all(video["is_short"] for video in shorts["videos"])
    assert sorted(ids(table.get("/api/videos?show=long").json())) == ["boss", "old"]


def test_sort_by_a_count_puts_hidden_counts_last(table):
    assert ids(table.get("/api/videos?sort=likes").json()) == ["short", "boss", "raid_100%", "old"]
    assert ids(table.get("/api/videos?sort=likes&order=asc").json()) == [
        "raid_100%",
        "boss",
        "short",
        "old",
    ]


def test_pages(table):
    first = table.get("/api/videos?sort=views&per_page=3").json()
    second = table.get("/api/videos?sort=views&per_page=3&page=2").json()
    assert ids(first) == ["short", "boss", "old"]
    assert ids(second) == ["raid_100%"]
    assert first["total"] == second["total"] == 4


@pytest.mark.parametrize(
    "params", ["sort=title", "order=up", "page=0", "per_page=500", "period=2d", "show=live"]
)
def test_unknown_filters_are_refused(table, params):
    assert table.get(f"/api/videos?{params}").status_code == 422


def test_one_video_by_its_id_for_its_page(table):
    listed = table.get("/api/videos").json()["videos"]
    found = table.get(f"/api/videos?video_id={listed[1]['id']}").json()
    assert ids(found) == [listed[1]["platform_id"]]
    assert table.get("/api/videos?video_id=999999").json()["videos"] == []
