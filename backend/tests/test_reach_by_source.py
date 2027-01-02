import database
import pytest
from test_studio import (
    CHANNEL,
    SOURCE_URL,
    client,
    fake_google,
    rows,
    seed,
    settings_for,
    sign_in,
    worker_tick,
)

from viewflare.analytics import studio, traffic
from viewflare.platforms import google

__all__ = ["client", "fake_google"]  # fixtures shared with the Studio tests

HEADER = (
    "date,channel_id,video_id,traffic_source_type,device_type,"
    "video_thumbnail_impressions,video_thumbnail_impressions_ctr\n"
)


def report(*lines: str) -> str:
    """Rows written as day,video,source,device,impressions,rate."""
    split = (line.split(",", 1) for line in lines)
    return HEADER + "".join(f"{day},{CHANNEL},{rest}\n" for day, rest in split)


DAYS = report(
    "20261201,v1,7,101,1000,0.01",
    "20261201,v1,7,102,3000,0.02",  # the same video, day and source on another device
    "20261201,v1,5,101,100,0.5",
    "20261202,v1,99,101,10,0.1",  # a code Google has not documented
    "20261201,v2,7,101,400,0.25",
    "20261201,v1,7,103,not-a-number,0.1",
    "20261201,v1,7",  # a truncated row
    "20261201,v1,3,101,0,",
)


def offer(fake, csv_text: str, created: str = "2026-12-03T00:00:00Z") -> None:
    fake.source_csv = csv_text
    fake.source_reports = [{"id": "s1", "createTime": created, "downloadUrl": SOURCE_URL}]


def sync(tmp_path) -> list[str]:
    conn = database.connect()
    try:
        return studio.sync_all(conn, settings_for(tmp_path), force=True)
    finally:
        conn.close()


def read(tmp_path, **scope) -> dict:
    conn = database.connect()
    try:
        return traffic.reach_by_source(conn, **scope)
    finally:
        conn.close()


def stored(tmp_path) -> list[tuple]:
    return [
        tuple(row)
        for row in rows(
            tmp_path,
            "SELECT day, video_platform_id, source, impressions, round(clicks::numeric, 4) "
            "FROM video_reach_source_days ORDER BY day, video_platform_id, source",
        )
    ]


def set_formats(tmp_path) -> None:
    conn = database.connect()
    with conn.transaction():
        conn.execute("UPDATE videos SET format = 'video' WHERE platform_id = 'v1'")
        conn.execute("UPDATE videos SET format = 'short' WHERE platform_id = 'v2'")
    conn.close()


def test_the_job_is_created_once_and_rows_are_summed(client, fake_google, tmp_path):
    channel, _ = seed(tmp_path)
    offer(fake_google, DAYS)
    sign_in(client, channel)
    worker_tick(tmp_path)

    assert [job["reportTypeId"] for job in fake_google.jobs] == [
        google.REACH_REPORT,
        google.REACH_SOURCE_REPORT,
    ]
    assert stored(tmp_path) == [
        ("20261201", "v1", "3", 0, 0.0),
        ("20261201", "v1", "5", 100, 50.0),
        ("20261201", "v1", "7", 4000, 70.0),
        ("20261201", "v2", "7", 400, 100.0),
        ("20261202", "v1", "99", 10, 1.0),
    ]
    fake_google.calls.clear()
    errors = sync(tmp_path)
    assert errors == []
    assert ("POST", "jobs") not in fake_google.calls


def test_the_same_or_a_corrected_report_never_counts_twice(client, fake_google, tmp_path):
    channel, _ = seed(tmp_path)
    offer(fake_google, DAYS)
    sign_in(client, channel)
    worker_tick(tmp_path)
    before = stored(tmp_path)
    sync(tmp_path)
    assert stored(tmp_path) == before

    # Google publishes day 1 again, with fewer sources: it replaces that day only.
    offer(fake_google, report("20261201,v1,7,101,500,0.1"), "2026-12-04T00:00:00Z")
    sync(tmp_path)
    assert stored(tmp_path) == [
        ("20261201", "v1", "7", 500, 50.0),
        ("20261202", "v1", "99", 10, 1.0),
    ]


def test_shorts_are_apart_and_an_unknown_code_stays_visible(client, fake_google, tmp_path):
    channel, _ = seed(tmp_path)
    offer(fake_google, DAYS + f"20261201,{CHANNEL},gone,7,101,50,0.2\n")
    sign_in(client, channel)
    worker_tick(tmp_path)
    set_formats(tmp_path)

    found = read(tmp_path, channel_id=channel)
    assert found["long"]["impressions"] == 4110
    assert found["long"]["ctr"] == pytest.approx(121 / 4110)
    assert [(s["source"], s["label"], s["impressions"]) for s in found["long"]["sources"]] == [
        ("suggested", "Suggested videos", 4000),
        ("search", "Search", 100),
        ("unknown:99", "Unknown (99)", 10),
        ("browse", "Browse", 0),
    ]
    assert found["long"]["sources"][-1]["ctr"] is None
    assert (found["shorts"]["impressions"], found["shorts"]["ctr"]) == (400, 0.25)
    assert found["unknown"]["impressions"] == 50  # a video ViewFlare does not list

    video = rows(tmp_path, "SELECT id FROM videos WHERE platform_id = 'v1'")[0]["id"]
    one = read(tmp_path, video_id=video, start="2026-12-02", end="2026-12-02")
    assert one["long"]["impressions"] == 10
    assert one["shorts"] == {"impressions": 0, "clicks": 0, "ctr": None, "sources": []}
    with pytest.raises(ValueError):
        read(tmp_path)


def test_every_reach_code_has_a_known_source_name():
    assert set(traffic.REACH_GROUPS.values()) <= set(traffic.LABELS)
    assert traffic.reach_source("32") == "other"
    assert not set(traffic.REACH_GROUPS) & traffic.REACH_OTHER


@pytest.mark.parametrize(
    "broken",
    [
        {"source_error": google.GoogleError("Google error 429: slow down", 429)},
        {"source_csv": "date,video_id\n20261201,v1\n"},
    ],
)
def test_a_failing_report_by_source_keeps_the_overall_figures(
    client, fake_google, tmp_path, broken
):
    channel, _ = seed(tmp_path)
    offer(fake_google, DAYS)
    for name, value in broken.items():
        setattr(fake_google, name, value)
    sign_in(client, channel)
    worker_tick(tmp_path)

    assert rows(tmp_path, "SELECT count(*) AS n FROM video_reach_days")[0]["n"] == 3
    connection = rows(tmp_path, "SELECT studio_error, studio_synced_at FROM google_connections")[0]
    assert connection["studio_error"] is None and connection["studio_synced_at"]
    (job,) = rows(tmp_path, "SELECT * FROM reach_source_jobs")
    assert job["reach_after"] is None and stored(tmp_path) == []
    if "source_error" in broken:
        state = client.get("/api/channels").json()[0]["accounts"][0]["google"]
        assert state["reporting_pending"] and not state["sync_pending"]
        with database.connect() as conn:
            conn.execute("UPDATE reporting_usage SET retry_at = now() - interval '1 second'")
            conn.execute("UPDATE google_connections SET reporting_again_at = now()")
    else:
        assert job["error"]

    fake_google.source_error = None
    offer(fake_google, DAYS)
    worker_tick(tmp_path) if "source_error" in broken else sync(tmp_path)
    assert stored(tmp_path)
    assert rows(tmp_path, "SELECT error FROM reach_source_jobs")[0]["error"] is None


def test_many_waiting_reports_are_read_over_several_syncs(
    client, fake_google, tmp_path, monkeypatch
):
    monkeypatch.setattr(studio, "MAX_REPORTS_PER_SYNC", 1)
    channel, _ = seed(tmp_path)
    fake_google.source_csv = DAYS
    fake_google.source_reports = [
        {"createTime": f"2026-12-0{day}T00:00:00Z", "downloadUrl": SOURCE_URL} for day in (4, 3)
    ]
    sign_in(client, channel)
    worker_tick(tmp_path)
    marker = rows(tmp_path, "SELECT reach_after FROM reach_source_jobs")[0]["reach_after"]
    assert marker == "2026-12-03T00:00:00Z"  # the oldest first


def test_disconnecting_removes_the_figures_by_source(client, fake_google, tmp_path):
    channel, _ = seed(tmp_path)
    offer(fake_google, DAYS)
    sign_in(client, channel)
    worker_tick(tmp_path)
    response = client.delete(f"/api/channels/{channel}/google")
    assert response.status_code == 200
    for table in ("reach_source_jobs", "video_reach_source_days"):
        assert rows(tmp_path, f"SELECT * FROM {table}") == []
