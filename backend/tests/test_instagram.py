"""Instagram: connecting with a token, fetching posts and reels, and staying out of the YouTube
figures. No network: a fake stands in for graph.facebook.com."""

import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import database
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from test_switch import NOW, add_channel, iso

from viewflare.app import create_app
from viewflare.channels import instagram
from viewflare.core.config import Settings
from viewflare.core.db import connect
from viewflare.jobs import scheduler
from viewflare.platforms import instagram_api
from viewflare.platforms.instagram_api import InstagramError

TOKEN = "IGAAtest-token"


def stamp(days: int) -> str:
    return (NOW - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S+0000")


def post(
    media_id: str, days: int = 10, kind: str = "IMAGE", product: str = "FEED", **extra
) -> dict:
    return {
        "id": media_id,
        "media_type": kind,
        "media_product_type": product,
        "caption": f"Caption {media_id}\nsecond line",
        "timestamp": stamp(days),
        "media_url": f"https://cdn.example/{media_id}.jpg",
        "thumbnail_url": f"https://cdn.example/{media_id}-thumb.jpg",
        "permalink": f"https://www.instagram.com/p/{media_id}/",
        "like_count": 7,
        "comments_count": 2,
        **extra,
    }


class FakeInstagram:
    """Stands in for every Instagram endpoint. Records the paths called."""

    def __init__(self):
        self.calls: list[str] = []
        self.users = {TOKEN: [("111", "studio")]}  # the accounts each token covers
        self.media = {
            "111": [post("m1", 2, "VIDEO", "REELS"), post("m2", 20, "CAROUSEL_ALBUM")],
        }
        self.metrics = {"views": 500, "reach": 300, "shares": 4, "saved": 3, "likes": 7}
        self.page_size = 50
        self.errors: dict[str, InstagramError] = {}  # by last part of the path

    def page(self, items: list, query: dict) -> bytes:
        start = int(query.get("after", 0))
        end = start + self.page_size
        reply = {
            "data": items[start:end],
            "paging": {"cursors": {"before": "0", "after": str(end)}},
        }
        if end < len(items):
            reply["paging"]["next"] = "https://elsewhere.example/next"
        return json.dumps(reply).encode()

    def __call__(self, url: str) -> bytes:
        parsed = urlparse(url)
        query = {key: values[0] for key, values in parse_qs(parsed.query).items()}
        path = parsed.path.removeprefix("/v27.0")
        self.calls.append(path)
        token = query["access_token"]
        last = path.rsplit("/", 1)[-1]
        for key in (f"{token}:{last}", path, last):
            if key in self.errors:
                raise self.errors[key]
        assert parsed.hostname == "graph.facebook.com"
        if token not in self.users:
            raise InstagramError("Instagram error 400, code 190.", 400, 190)
        if path == "/me/assigned_instagram_accounts":
            covered = [{"id": i, "username": name} for i, name in self.users[token]]
            return self.page(covered, query)
        if last == "media":
            return self.page(self.media.get(path.split("/")[1], []), query)
        assert last == "insights", path
        values = dict(self.metrics)
        if "ig_reels_avg_watch_time" in query["metric"]:
            values["ig_reels_avg_watch_time"] = 4500
        return json.dumps(
            {"data": [{"name": k, "values": [{"value": v}]} for k, v in values.items()]}
        ).encode()


@pytest.fixture
def fake(monkeypatch) -> FakeInstagram:
    fake = FakeInstagram()
    monkeypatch.setattr(instagram_api, "send", fake)
    return fake


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        database_url=database.URL, data_dir=tmp_path, secret_key=Fernet.generate_key().decode()
    )


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings), base_url="http://localhost") as client:
        yield client


@pytest.fixture
def conn(client, settings):
    conn = connect(settings.database_url)
    yield conn
    conn.close()


def channel_with(conn, name: str = "A", handle: str | None = "@studio") -> int:
    with conn.transaction():
        channel = conn.execute(
            "INSERT INTO channels (name) VALUES (%s) RETURNING id", (name,)
        ).fetchone()[0]
        if handle:
            conn.execute(
                "INSERT INTO accounts (channel_id, platform, handle) VALUES (%s, 'instagram', %s)",
                (channel, handle),
            )
    return channel


def link(client, channel: int, token: str = TOKEN):
    return client.post(f"/api/channels/{channel}/instagram", json={"token": token})


def rows(conn, sql: str) -> list[dict]:
    return [dict(row) for row in conn.execute(sql)]


def account_of(client, channel: int) -> dict:
    found = next(c for c in client.get("/api/channels").json() if c["id"] == channel)
    return next(a for a in found["accounts"] if a["platform"] == "instagram")


def test_connect_resolves_the_linked_account_and_stores_posts(client, conn, fake, settings):
    channel = channel_with(conn, handle="@Studio")
    response = link(client, channel)
    assert response.status_code == 200

    account = account_of(client, channel)
    assert account["platform_id"] == "111"
    assert account["instagram"]["connected"] is True
    assert account["instagram"]["posts"] == 2
    assert account["instagram"]["error"] is None
    stored = conn.execute("SELECT access_token FROM instagram_connections").fetchone()[0]
    assert TOKEN not in stored
    assert TOKEN not in client.get("/api/channels").text

    reel, carousel = rows(conn, "SELECT * FROM videos ORDER BY platform_id")
    assert (reel["media_type"], reel["title"], reel["views"]) == ("reel", "Caption m1", 500)
    assert (reel["reach"], reel["shares"], reel["saves"]) == (300, 4, 3)
    assert reel["avg_watch_seconds"] == 4.5
    assert reel["thumbnail_url"].endswith("m1-thumb.jpg")
    assert carousel["media_type"] == "carousel"
    assert carousel["avg_watch_seconds"] is None
    assert reel["score"] is None and reel["views_24h"] is None
    snapshot = rows(conn, "SELECT * FROM video_snapshots")[0]
    assert snapshot["views"] == 500 and snapshot["saves"] == 3


def test_a_token_for_another_account_is_refused(client, conn, fake):
    channel = channel_with(conn, handle="@someone")
    response = link(client, channel)
    assert response.status_code == 422
    assert "@studio" in response.json()["detail"]["message"]
    assert TOKEN not in response.text
    assert rows(conn, "SELECT * FROM instagram_connections") == []


def test_once_known_the_account_is_matched_by_id(client, conn, fake):
    channel = channel_with(conn)
    link(client, channel)
    fake.users["second"] = [("111", "renamed")]
    renamed = link(client, channel, "second")
    assert renamed.status_code == 200
    assert account_of(client, channel)["handle"] == "@renamed"
    fake.users["third"] = [("222", "renamed")]  # same name, another account
    other = link(client, channel, "third")
    assert other.status_code != 200


def test_one_account_never_moves_to_another_channel(client, conn, fake):
    link(client, channel_with(conn, "A"))
    response = link(client, channel_with(conn, "B", handle=None))
    assert "channel A" in response.json()["detail"]["message"]


def test_a_channel_without_an_instagram_link_gets_the_tokens_account(client, conn, fake):
    channel = channel_with(conn, handle=None)
    response = link(client, channel)
    assert response.status_code == 200
    assert account_of(client, channel)["url"] == "https://www.instagram.com/studio"


@pytest.mark.parametrize("token", ["", "two words", "x" * 2000, "nope"])
def test_a_bad_token_is_refused_without_repeating_it(client, conn, fake, token):
    response = link(client, channel_with(conn), token)
    assert response.status_code >= 400
    assert not token or token not in response.text


def test_disconnect_keeps_the_posts(client, conn, fake):
    channel = channel_with(conn)
    link(client, channel)
    account = account_of(client, channel)
    response = client.delete(f"/api/accounts/{account['id']}/instagram")
    assert response.status_code == 200
    assert "instagram" not in account_of(client, channel)
    assert len(rows(conn, "SELECT * FROM videos")) == 2


TWO = [("222", "kitchen"), ("111", "studio")]


def test_of_several_accounts_the_linked_one_is_taken(client, conn, fake):
    fake.users[TOKEN] = TWO
    fake.page_size = 1  # the list of accounts has pages too
    channel = channel_with(conn, handle="@studio")
    response = link(client, channel)
    assert response.status_code == 200
    assert account_of(client, channel)["platform_id"] == "111"
    assert len(rows(conn, "SELECT * FROM instagram_connections")) == 1


def test_several_accounts_and_no_link_asks_which_one(client, conn, fake):
    fake.users[TOKEN] = TWO
    channel = channel_with(conn, handle=None)
    response = link(client, channel)
    assert response.status_code == 200
    assert response.json()["connected"] is False
    assert [a["username"] for a in response.json()["choose"]] == ["kitchen", "studio"]
    assert rows(conn, "SELECT * FROM accounts") == []

    picked = client.post(
        f"/api/channels/{channel}/instagram", json={"token": TOKEN, "user_id": "111"}
    )
    assert picked.json()["connected"] is True
    assert account_of(client, channel)["handle"] == "@studio"


def add(client, **body):
    return client.post("/api/channels/instagram", json={"token": TOKEN, **body})


def test_a_channel_is_created_from_instagram_in_one_go(client, conn, fake):
    response = add(client)
    assert response.status_code == 200
    channel = response.json()["channel"]
    assert channel["name"] == "studio"
    assert account_of(client, channel["id"])["instagram"]["posts"] == 2


def test_a_refused_token_leaves_no_channel(client, conn, fake):
    response = client.post("/api/channels/instagram", json={"token": "IGAAwrong"})
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "token"
    assert rows(conn, "SELECT * FROM channels") == []


def test_a_new_channel_from_a_token_with_several_accounts(client, conn, fake):
    fake.users[TOKEN] = TWO
    channel_with(conn, name="Old", handle="@kitchen")
    found = add(client).json()["choose"]
    assert [(a["username"], a["channel"]) for a in found] == [("kitchen", "Old"), ("studio", None)]
    assert len(rows(conn, "SELECT * FROM channels")) == 1

    taken = add(client, user_id=found[0]["user_id"])
    assert "belongs to the channel Old" in taken.json()["detail"]["message"]
    assert len(rows(conn, "SELECT * FROM channels")) == 1

    assert add(client, user_id="111").json()["channel"]["name"] == "studio"
    assert len(rows(conn, "SELECT * FROM channels")) == 2


def test_an_account_already_used_creates_no_channel(client, conn, fake):
    add(client)
    response = add(client)
    assert response.status_code == 422
    assert "belongs to the channel studio" in response.json()["detail"]["message"]
    assert len(rows(conn, "SELECT * FROM channels")) == 1


def test_a_token_that_covers_no_account_is_refused(client, conn, fake):
    fake.users[TOKEN] = []
    response = link(client, channel_with(conn))
    assert "no Instagram account" in response.json()["detail"]["message"]


def test_no_figure_for_any_post_is_said(client, conn, fake, settings):
    refusal = InstagramError("Instagram error 400, code 100.", 400, 100)
    fake.errors["insights"] = refusal
    channel = channel_with(conn)
    link(client, channel)
    assert account_of(client, channel)["instagram"]["error"] == instagram.NO_FIGURES
    # Still said at the next refresh, when no post is due again.
    assert instagram.sync_all(conn, settings) == [instagram.NO_FIGURES]
    del fake.errors["insights"]
    with conn.transaction():
        conn.execute("UPDATE videos SET insights_at = NULL")
    assert instagram.sync_all(conn, settings) == []


def test_an_expired_token_asks_to_reconnect(client, conn, fake, settings):
    channel = channel_with(conn)
    link(client, channel)
    del fake.users[TOKEN]
    assert instagram.sync_all(conn, settings) == [instagram.RECONNECT]
    state = account_of(client, channel)["instagram"]
    assert state["needs_reconnect"] is True and state["error"] == instagram.RECONNECT
    calls = len(fake.calls)
    instagram.sync_all(conn, settings)
    assert len(fake.calls) == calls  # no call with a dead token
    assert not instagram.is_due(conn, datetime.now(UTC))
    fake.users[TOKEN] = [("111", "studio")]
    link(client, channel)
    assert account_of(client, channel)["instagram"]["needs_reconnect"] is False


def test_a_missing_metric_is_unknown_not_zero(client, conn, fake):
    fake.metrics = {"reach": 10}
    link(client, channel_with(conn))
    stored = rows(conn, "SELECT * FROM videos WHERE platform_id = 'm2'")[0]
    assert stored["reach"] == 10
    assert stored["views"] is None and stored["saves"] is None and stored["shares"] is None
    assert stored["likes"] == 7


def test_a_post_without_insights_keeps_its_likes(client, conn, fake, settings):
    fake.errors["/m2/insights"] = InstagramError("Instagram error 400, code 100.", 400, 100)
    link(client, channel_with(conn))
    refused, reel = (
        rows(conn, f"SELECT * FROM videos WHERE platform_id = '{key}'")[0] for key in ("m2", "m1")
    )
    assert refused["views"] is None and refused["likes"] == 7
    assert reel["views"] == 500
    assert instagram.sync_all(conn, settings) == []
    assert fake.calls.count("/m2/insights") == 1  # not asked again right away


def test_every_page_is_read_and_stories_are_skipped(client, conn, fake):
    fake.page_size = 2
    fake.media["111"] = [post(f"p{n}", n + 1) for n in range(5)]
    fake.media["111"].append(post("s1", 0, "VIDEO", "STORY"))
    link(client, channel_with(conn))
    assert len(rows(conn, "SELECT * FROM videos")) == 5
    assert fake.calls.count("/111/media") == 3


def test_a_field_meta_refuses_is_dropped(client, conn, fake, monkeypatch):
    def send(url):
        if "/media?" in url and "media_product_type" in url:
            raise InstagramError("Instagram error 400, code 100.", 400, 100)
        return fake(url)

    fake.media["111"] = [post("r", 1, "VIDEO", "", permalink="https://www.instagram.com/reel/r/")]
    monkeypatch.setattr(instagram_api, "send", send)
    link(client, channel_with(conn))
    assert rows(conn, "SELECT media_type FROM videos") == [{"media_type": "reel"}]


def test_a_removed_post_leaves_the_count(client, conn, fake, settings):
    channel = channel_with(conn)
    link(client, channel)
    fake.media["111"].pop()
    instagram.sync_all(conn, settings)
    assert account_of(client, channel)["instagram"]["posts"] == 1


def test_figures_of_old_posts_are_asked_once_a_day(client, conn, fake, settings):
    link(client, channel_with(conn))
    instagram.sync_all(conn, settings)
    assert fake.calls.count("/m1/insights") == 1
    with conn.transaction():
        conn.execute("UPDATE videos SET insights_at = %s", (iso(NOW - timedelta(hours=2)),))
    instagram.sync_all(conn, settings)
    assert fake.calls.count("/m1/insights") == 2  # two days old
    assert fake.calls.count("/m2/insights") == 1  # twenty days old
    assert rows(conn, "SELECT views FROM videos WHERE platform_id = 'm2'")[0]["views"] == 500


def test_a_rate_limit_stops_and_keeps_what_was_read(client, conn, fake, settings):
    fake.errors["insights"] = InstagramError("Instagram error 429.", 429)
    channel = channel_with(conn)
    link(client, channel)
    assert sum(call.endswith("/insights") for call in fake.calls) == 1
    state = account_of(client, channel)["instagram"]
    assert state["error"] == instagram.SLOW_DOWN and state["posts"] == 2
    assert state["needs_reconnect"] is False


def test_one_failing_account_does_not_stop_the_others(client, conn, fake, settings):
    fake.users["other"] = [("222", "second")]
    fake.media["222"] = [post("z1")]
    first, second = channel_with(conn, "A"), channel_with(conn, "B", handle="@second")
    link(client, first)
    link(client, second, "other")
    fake.errors[f"{TOKEN}:media"] = InstagramError("Instagram error 500.", 500)
    fake.media["222"].append(post("z2"))
    assert instagram.sync_all(conn, settings) == ["Instagram error 500."]
    assert account_of(client, second)["instagram"]["posts"] == 2
    assert account_of(client, first)["instagram"]["posts"] == 2


def test_the_switches_of_a_channel_apply(client, conn, fake, settings):
    channel = channel_with(conn)
    client.patch(f"/api/channels/{channel}/features", json={"features": {"stats_history": False}})
    link(client, channel)
    assert rows(conn, "SELECT * FROM video_snapshots") == []
    client.patch(f"/api/channels/{channel}/features", json={"features": {"video_stats": False}})
    calls = len(fake.calls)
    instagram.sync_all(conn, settings)
    assert len(fake.calls) == calls


def test_a_paused_channel_is_not_due_over_and_over(client, conn, fake):
    channel = channel_with(conn)
    client.patch(f"/api/channels/{channel}/features", json={"features": {"video_stats": False}})
    link(client, channel)
    assert account_of(client, channel)["instagram"]["paused"] is True
    with conn.transaction():
        conn.execute(
            "INSERT INTO job_runs (job, started_at) VALUES ('instagram', %s)",
            (iso(datetime.now(UTC)),),
        )
    assert not instagram.is_due(conn, datetime.now(UTC))


def test_a_pasted_link_finds_the_connected_account(client, conn, fake):
    link(client, channel_with(conn, "A"))
    response = client.post(
        "/api/channels", json={"name": "B", "instagram_url": "https://instagram.com/Studio"}
    )
    assert response.status_code == 409


def test_the_hourly_job_needs_no_youtube_key(client, conn, fake, settings):
    channel = channel_with(conn)
    link(client, channel)
    with conn.transaction():
        conn.execute("UPDATE instagram_connections SET synced_at = NULL, error = NULL")
    scheduler.AutoRefresh(settings.database_url, "", settings).tick()
    assert account_of(client, channel)["instagram"]["synced_at"] is not None
    run = conn.execute("SELECT ok FROM job_runs WHERE job = 'instagram'").fetchone()
    assert run["ok"] == 1
    assert not instagram.is_due(conn, datetime.now(UTC))


def test_the_client_only_ever_calls_instagram():
    with pytest.raises(InstagramError):
        instagram_api.send("https://elsewhere.example/?access_token=x")


def existing_pages(client, video_ids: list[int]) -> dict:
    """What every page of the app answers with YouTube chosen, apart from what Settings says
    about Instagram and what the pages say about the other networks (test_networks.py)."""
    paths = [
        "/api/filter-channels",
        "/api/overview",
        "/api/growth",
        "/api/insights",
        "/api/comments",
        "/api/inbox-counts",
        "/api/search-terms",
        "/api/changes",
        "/api/traffic",
        "/api/money",
        "/api/summary",
        "/api/videos?network=youtube",
        "/api/videos?network=youtube&sort=views&show=short",
        "/api/videos?network=youtube&show=long",
        "/api/videos?network=youtube&q=Caption",
        "/api/retention?" + "&".join(f"video_id={i}" for i in video_ids),
    ]
    for video_id in video_ids:
        paths += [
            f"/api/videos?network=youtube&video_id={video_id}",
            f"/api/videos/{video_id}/reach",
            f"/api/comments?video_id={video_id}",
            f"/api/changes?video_id={video_id}",
        ]
    found = {path: client.get(path).json() for path in paths}
    for channel in [*found["/api/filter-channels"], *found["/api/overview"]["channels"]]:
        del channel["networks"]
    for path, answer in found.items():
        if path.startswith("/api/videos?"):
            for channel in answer["channels"]:
                channel["accounts"] = [a for a in channel["accounts"] if a["platform"] == "youtube"]
    channels = client.get("/api/channels").json()
    for channel in channels:
        for account in channel["accounts"]:
            if account["platform"] == "instagram":
                account.pop("instagram", None)
                del account["platform_id"], account["url"]
    found["/api/channels"] = channels
    return found


def test_instagram_posts_change_nothing_on_the_existing_pages(client, conn, fake, settings):
    with conn.transaction():
        channel = add_channel(conn, "A")
        conn.execute(
            "INSERT INTO accounts (channel_id, platform, handle) VALUES (%s, 'instagram', %s)",
            (channel, "@studio"),
        )
        # A finished YouTube run, so no answer depends on the time of the question.
        conn.execute(
            "INSERT INTO job_runs (job, started_at, finished_at, ok) "
            "VALUES ('videos', %s, %s, true)",
            (iso(NOW), iso(NOW)),
        )
    # IDs the new posts will get, asked about before they exist too.
    last = conn.execute("SELECT max(id) FROM videos").fetchone()[0]
    ids = [1, last + 1, last + 2, last + 3]
    before = existing_pages(client, ids)
    assert before["/api/videos?network=youtube"]["total"] > 0

    fake.media["111"].append(post("m3", 0, "VIDEO", "REELS"))
    fake.metrics = {"views": 10_000_000, "likes": 1}
    link(client, channel)
    assert len(rows(conn, "SELECT * FROM videos WHERE media_type IS NOT NULL")) == 3

    assert existing_pages(client, ids) == before
