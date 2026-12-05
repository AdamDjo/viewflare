from datetime import UTC, datetime
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from viewflare import videos, youtube
from viewflare.app import create_app
from viewflare.config import Settings
from viewflare.db import connect

LORE = "UC" + "a" * 22
RAID = "UC" + "b" * 22


def video_item(video_id: str, published: str, **stats: str) -> dict:
    return {
        "id": video_id,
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
            channel = query["id"]
            if channel in self.failing:
                raise youtube.YouTubeError("YouTube API error 500: Backend Error")
            if channel not in self.uploads:
                return {"items": []}
            playlist = "UU" + channel[2:]
            return {
                "items": [
                    {"id": channel, "contentDetails": {"relatedPlaylists": {"uploads": playlist}}}
                ]
            }

        if endpoint == "playlistItems":
            channel = "UC" + query["playlistId"][2:]
            assert int(query["maxResults"]) <= 50
            start = int(query.get("pageToken", 0))
            items = self.uploads[channel][start : start + self.page_size]
            page = {"items": [{"contentDetails": {"videoId": v["id"]}} for v in items]}
            if start + self.page_size < len(self.uploads[channel]):
                page["nextPageToken"] = str(start + self.page_size)
            return page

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
        create_app(Settings(db_path=tmp_path / "viewflare.db", youtube_api_key=api_key))
    )


def add_channel(tmp_path, name: str, platform_id: str | None, *, archived: bool = False) -> int:
    """Insert a channel with one YouTube account straight into the database."""
    conn = connect(tmp_path / "viewflare.db")
    with conn:
        channel_id = conn.execute(
            "INSERT INTO channels (name, archived_at) VALUES (?, ?)",
            (name, "2026-01-01" if archived else None),
        ).lastrowid
        conn.execute(
            "INSERT INTO accounts (channel_id, platform, platform_id, handle) "
            "VALUES (?, 'youtube', ?, ?)",
            (channel_id, platform_id, f"@{name.lower()}"),
        )
    conn.close()
    return channel_id


def test_fetch_videos_reads_every_page_newest_first(fake_youtube):
    fake_youtube.page_size = 2
    found = youtube.fetch_videos(LORE, "test-key")

    assert [v.video_id for v in found] == ["lore3", "lore2", "lore1"]
    # One call for the uploads playlist, then a playlist page and its stats per 2 videos.
    assert fake_youtube.calls == ["channels", "playlistItems", "videos", "playlistItems", "videos"]


def test_fetch_videos_keeps_hidden_counts_empty(fake_youtube):
    by_id = {v.video_id: v for v in youtube.fetch_videos(LORE, "test-key")}

    assert by_id["lore2"].views == 1500
    assert by_id["lore2"].likes == 90
    assert by_id["lore2"].comments == 12
    assert by_id["lore1"].likes is None  # likes hidden
    assert by_id["lore3"].comments is None  # comments turned off
    assert by_id["lore2"].thumbnail_url == "https://i.ytimg.example/lore2.jpg"


def test_fetch_videos_skips_private_videos(fake_youtube):
    fake_youtube.missing = {"lore1"}
    assert [v.video_id for v in youtube.fetch_videos(LORE, "test-key")] == ["lore3", "lore2"]


def test_fetch_videos_of_a_vanished_channel(monkeypatch):
    monkeypatch.setattr(youtube, "get_json", FakeYouTube({}))
    with pytest.raises(youtube.YouTubeError, match="no longer exists"):
        youtube.fetch_videos(LORE, "test-key")


def test_videos_list_is_empty_and_free_before_a_refresh(tmp_path, fake_youtube):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        body = client.get("/api/videos").json()

    assert fake_youtube.calls == []
    assert body["quota"] == {"used": 0, "limit": videos.DAILY_QUOTA}
    assert body["channels"][0]["name"] == "Lore"
    assert body["channels"][0]["videos"] == []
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
    assert [v["platform_id"] for v in lore["videos"]] == ["lore3", "lore2", "lore1"]
    assert [v["platform_id"] for v in raid["videos"]] == ["raid1"]
    first = lore["videos"][1]
    assert first["title"] == "Video lore2"
    assert first["published_at"] == "2026-11-20T18:00:00Z"
    assert (first["views"], first["likes"], first["comments"]) == (1500, 90, 12)
    assert first["url"] == "https://www.youtube.com/watch?v=lore2"
    assert lore["accounts"][0]["videos_synced_at"] is not None
    assert lore["accounts"][0]["videos_error"] is None
    # Three units per small channel: uploads playlist, one page, its stats.
    assert listed["quota"]["used"] == 6


def test_refresh_updates_stats_and_drops_removed_videos(tmp_path, fake_youtube):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        client.post("/api/videos/refresh")
        fake_youtube.uploads[LORE][0]["statistics"]["viewCount"] = "2000"
        fake_youtube.missing = {"lore1"}
        body = client.post("/api/videos/refresh").json()

    lore = body["channels"][0]
    assert [v["platform_id"] for v in lore["videos"]] == ["lore3", "lore2"]
    assert lore["videos"][1]["views"] == 2000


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
        fake_youtube.failing = {LORE}
        fake_youtube.uploads[RAID].append(video_item("raid2", "2026-12-02T12:00:00Z"))
        body = client.post("/api/videos/refresh").json()

    lore, raid = body["channels"]
    assert lore["accounts"][0]["videos_error"] == "YouTube API error 500: Backend Error"
    assert len(lore["videos"]) == 3
    assert [v["platform_id"] for v in raid["videos"]] == ["raid2", "raid1"]
    assert raid["accounts"][0]["videos_error"] is None


def test_refresh_stops_at_the_daily_budget(tmp_path, fake_youtube):
    db_path = tmp_path / "viewflare.db"
    with make_client(tmp_path):
        add_channel(tmp_path, "Lore", LORE)
        add_channel(tmp_path, "Raid", RAID)
        conn = connect(db_path)
        videos.refresh_youtube_videos(conn, "test-key", budget=3)
        accounts = conn.execute(
            "SELECT videos_synced_at, videos_error FROM accounts ORDER BY id"
        ).fetchall()
        assert videos.quota_used(conn) == 3
        conn.close()

    assert accounts[0]["videos_synced_at"] is not None
    assert accounts[1]["videos_synced_at"] is None
    assert "quota is used up" in accounts[1]["videos_error"]
    assert fake_youtube.calls.count("channels") == 1


def test_refresh_needs_an_api_key(tmp_path, fake_youtube):
    with make_client(tmp_path, api_key="") as client:
        response = client.post("/api/videos/refresh")
    assert response.status_code == 400
    assert "YOUTUBE_API_KEY" in response.json()["detail"]["message"]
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
    assert len(body["channels"][0]["videos"]) == 3


def test_quota_day_follows_pacific_time():
    # 07:00 UTC on 5 December is still 4 December in California.
    assert videos.quota_day(datetime(2026, 12, 5, 7, 0, tzinfo=UTC)) == "2026-12-04"
    assert videos.quota_day(datetime(2026, 12, 5, 9, 0, tzinfo=UTC)) == "2026-12-05"


def test_a_second_refresh_is_refused_while_one_runs(tmp_path, fake_youtube):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        assert videos._refresh_lock.acquire(blocking=False)
        try:
            response = client.post("/api/videos/refresh")
        finally:
            videos._refresh_lock.release()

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
        lore = client.post("/api/videos/refresh").json()["channels"][0]

    assert lore["videos"] == []
    assert lore["accounts"][0]["videos_error"] is None


def test_an_odd_reply_keeps_the_stored_videos(tmp_path, fake_youtube, monkeypatch):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        client.post("/api/videos/refresh")
        monkeypatch.setattr(youtube, "get_json", lambda url, api_key: {"items": [{"id": LORE}]})
        lore = client.post("/api/videos/refresh").json()["channels"][0]

    assert len(lore["videos"]) == 3
    assert lore["accounts"][0]["videos_error"] is not None


def test_a_malformed_reply_is_recorded_not_a_crash(tmp_path, monkeypatch):
    monkeypatch.setattr(youtube, "get_json", lambda url, api_key: {"items": [{}]})
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        response = client.post("/api/videos/refresh")

    assert response.status_code == 200
    error = response.json()["channels"][0]["accounts"][0]["videos_error"]
    assert error == "YouTube did not say where this channel's videos are."


def test_videos_without_a_release_date_are_left_out(fake_youtube):
    fake_youtube.uploads[LORE].append(video_item("soon", ""))
    assert "soon" not in [v.video_id for v in youtube.fetch_videos(LORE, "test-key")]
