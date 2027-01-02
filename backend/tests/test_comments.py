"""Comments to answer: fetched read-only, kept when the owner has not replied."""

from urllib.parse import parse_qs, urlparse

import database
import pytest
from test_videos import LORE, RAID, FakeYouTube, add_channel, make_client, video_item

from viewflare.analytics import overview
from viewflare.inbox import comments
from viewflare.jobs import scheduler
from viewflare.platforms import youtube


def thread(comment_id, text, author="Fan", author_id="UCfan", replies=(), total=None, day="05"):
    return {
        "snippet": {
            "totalReplyCount": len(replies) if total is None else total,
            "topLevelComment": {
                "id": comment_id,
                "snippet": {
                    "authorDisplayName": author,
                    "authorChannelId": {"value": author_id},
                    "textDisplay": text,
                    "publishedAt": f"2026-12-{day}T10:00:00Z",
                    "likeCount": 2,
                },
            },
        },
        "replies": {"comments": [{"snippet": {"authorChannelId": {"value": r}}} for r in replies]},
    }


class FakeComments(FakeYouTube):
    """The fake YouTube API, plus comment threads per video."""

    def __init__(self, uploads, threads):
        super().__init__(uploads)
        self.threads = threads
        self.comment_calls: list[dict] = []

    def __call__(self, url, api_key):
        endpoint = urlparse(url).path.rsplit("/", 1)[-1]
        if endpoint != "commentThreads":
            return super().__call__(url, api_key)
        assert api_key not in url
        query = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        self.comment_calls.append(query)
        found = self.threads.get(query["videoId"], [])
        if isinstance(found, Exception):
            raise found
        return {"items": found}


@pytest.fixture
def fake(monkeypatch):
    api = FakeComments(
        {
            LORE: [
                video_item("lore1", "2026-12-01T18:00:00Z", commentCount="5"),
                video_item("lore2", "2026-11-01T18:00:00Z", commentCount="0"),
                video_item("lore3", "2026-10-01T18:00:00Z", commentCount="2"),
            ],
            RAID: [video_item("raid1", "2026-12-02T12:00:00Z", commentCount="1")],
        },
        {
            "lore1": [
                thread("q1", "How do I get the mount?", day="06"),
                thread("n1", "Great video", day="07"),
                thread("a1", "Where is it?", replies=[LORE, "UCother"]),  # the owner answered
                thread("own", "Pinned: link below", author_id=LORE),  # written by the owner
                thread("long", "Does this still work?", replies=["UCfan"], total=9),  # cut short
                thread("fr", "Pourquoi ce choix", day="04"),
            ],
            "lore3": [thread("old", "Is there a guide?", day="01")],
            "raid1": [thread("r1", "Tips for the boss?")],
        },
    )
    monkeypatch.setattr(youtube, "get_json", api)
    return api


def sync(tmp_path):
    conn = database.connect()
    try:
        return comments.sync_all(conn, "test-key")
    finally:
        conn.close()


def refresh(tmp_path):
    conn = database.connect()
    try:
        scheduler.videos.refresh_youtube_videos(conn, "test-key")
        return comments.sync_all(conn, "test-key")
    finally:
        conn.close()


@pytest.mark.parametrize(
    ("text", "question"),
    [
        ("How do I do this", True),
        ("this is great?", True),
        ("¿Dónde está", True),
        ("Pourquoi ce choix", True),
        ("Thanks, loved it", False),
        ("The how-to part was good", False),
        ("", False),
    ],
)
def test_is_question(text, question):
    assert comments.is_question(text) is question


def test_unanswered_comments_are_listed_per_channel_questions_first(tmp_path, fake):
    with make_client(tmp_path) as client:
        lore = add_channel(tmp_path, "Lore", LORE)
        add_channel(tmp_path, "Raid", RAID)
        assert refresh(tmp_path) == []
        body = client.get("/api/comments").json()

    by_name = {c["name"]: c for c in body["channels"]}
    lore_comments = by_name["Lore"]["comments"]
    # Questions first, newest first inside each group.
    assert [c["id"] for c in lore_comments] == ["q1", "fr", "old", "n1"]
    assert [c["is_question"] for c in lore_comments] == [True, True, True, False]
    assert (by_name["Lore"]["total"], by_name["Lore"]["questions"]) == (4, 3)
    assert [c["id"] for c in by_name["Raid"]["comments"]] == ["r1"]
    assert by_name["Lore"]["id"] == lore
    first = lore_comments[0]
    assert first["url"] == "https://studio.youtube.com/video/lore1/comments"
    assert first["video_title"] == "Video lore1"
    assert first["author"] == "Fan"


def test_comments_cost_one_unit_per_video_and_skip_videos_without_comments(tmp_path, fake):
    with make_client(tmp_path):
        add_channel(tmp_path, "Lore", LORE)
        refresh(tmp_path)
    # lore2 has no comments: no call. lore1 and lore3 one call each.
    assert sorted(q["videoId"] for q in fake.comment_calls) == ["lore1", "lore3"]
    assert all(
        q["part"] == "snippet,replies" and q["textFormat"] == "plainText"
        for q in fake.comment_calls
    )
    conn = database.connect()
    assert videos_quota(conn) == 3 + 2  # the video refresh, then the comments
    conn.close()


def videos_quota(conn):
    return scheduler.videos.quota_used(conn)


def test_a_reply_from_the_owner_removes_the_comment_at_the_next_fetch(tmp_path, fake):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        refresh(tmp_path)
        fake.threads["lore1"] = [thread("q1", "How do I get the mount?", replies=[LORE])]
        fake.uploads[LORE][0]["statistics"]["commentCount"] = "6"  # the reply counts
        refresh(tmp_path)
        body = client.get("/api/comments").json()
    assert [c["id"] for c in body["channels"][0]["comments"]] == ["old"]  # lore3 stays


def test_the_feature_can_be_turned_off_per_channel(tmp_path, fake):
    with make_client(tmp_path) as client:
        lore = add_channel(tmp_path, "Lore", LORE)
        add_channel(tmp_path, "Raid", RAID)
        client.patch(f"/api/channels/{lore}/features", json={"features": {comments.FEATURE: False}})
        refresh(tmp_path)
        body = client.get("/api/comments").json()
    assert {q["videoId"] for q in fake.comment_calls} == {"raid1"}
    by_name = {c["name"]: c for c in body["channels"]}
    assert by_name["Lore"]["enabled"] is False
    assert by_name["Lore"]["comments"] == []
    assert by_name["Raid"]["enabled"] is True


def test_comments_turned_off_on_a_video_is_not_an_error(tmp_path, fake):
    fake.threads["lore1"] = youtube.YouTubeError(
        "YouTube API error 403: The video has disabled comments.",
        403,
    )
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        assert refresh(tmp_path) == []
        body = client.get("/api/comments").json()
    assert [c["id"] for c in body["channels"][0]["comments"]] == ["old"]
    assert body["channels"][0]["error"] is None


def test_a_failed_fetch_keeps_the_stored_comments_and_says_why(tmp_path, fake):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        refresh(tmp_path)
        fake.threads["lore1"] = youtube.YouTubeError("YouTube API error 500: Backend Error", 500)
        fake.uploads[LORE][0]["statistics"]["commentCount"] = "6"
        errors = refresh(tmp_path)
        body = client.get("/api/comments").json()
    assert errors == ["YouTube API error 500: Backend Error"]
    channel = body["channels"][0]
    assert channel["error"] == "YouTube API error 500: Backend Error"
    assert len(channel["comments"]) == 4  # nothing was lost


def test_the_quota_budget_stops_the_comment_calls(tmp_path, fake):
    with make_client(tmp_path):
        add_channel(tmp_path, "Lore", LORE)
        conn = database.connect()
        scheduler.videos.refresh_youtube_videos(conn, "test-key")
        used = videos_quota(conn)
        errors = comments.sync_all(conn, "test-key", budget=used)
        conn.close()
    assert fake.comment_calls == []
    assert "quota is used up" in errors[0]


def test_the_overview_says_how_many_comments_wait(tmp_path, fake):
    with make_client(tmp_path) as client:
        lore = add_channel(tmp_path, "Lore", LORE)
        refresh(tmp_path)
        today = client.get("/api/overview").json()["today"]
        item = next(i for i in today if i["kind"] == "comments")
        assert item["title"] == "4 comments to answer"
        assert item["detail"] == "3 questions among them"
        assert item["href"] == "#/inbox"
        client.patch(f"/api/channels/{lore}/features", json={"features": {comments.FEATURE: False}})
        today = client.get("/api/overview").json()["today"]
    assert all(i["kind"] != "comments" for i in today)


def test_comment_item_wording():
    assert overview._comments_item(1, 0)["title"] == "1 comment to answer"
    assert overview._comments_item(1, 0)["detail"] == "No question among them"
    assert overview._comments_item(2, 1)["detail"] == "1 question among them"


def test_the_hourly_refresh_also_fetches_comments(tmp_path, fake):
    with make_client(tmp_path) as client:
        add_channel(tmp_path, "Lore", LORE)
        conn = database.connect()
        assert scheduler.run_once(conn, "test-key") is True
        conn.close()
        body = client.get("/api/comments").json()
    assert body["channels"][0]["total"] == 4
    assert body["channels"][0]["synced_at"] is not None
