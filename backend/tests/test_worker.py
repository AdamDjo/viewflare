"""The worker: one round at a time, what stops one user never stops the others, and a run
cut in the middle is told apart from one still going."""

import contextlib
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import database
import psycopg
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from viewflare import __main__ as entry
from viewflare.app import create_app
from viewflare.core import deadline
from viewflare.core.config import Settings
from viewflare.core.db import SYSTEM, open_db, update_lock
from viewflare.jobs import companion, scheduler, state, worker
from viewflare.platforms import youtube

GUEST = 2
HELPER = Path(__file__).parent / "worker_process.py"


def sql(query: str, *params) -> list:
    """As the owner of the database, which sees every user's rows."""
    with psycopg.connect(database.URL, autocommit=True) as conn:
        cursor = conn.execute(query, params or None)
        return cursor.fetchall() if cursor.description else []


@pytest.fixture
def two_libraries():
    """The owner and a guest, each with one YouTube account due for a refresh."""
    sql(
        "INSERT INTO users (email, hashed_password, is_verified) "
        "VALUES ('guest@example.com', '!', true)"
    )
    for user, platform_id in ((database.OWNER, "UC-owner"), (GUEST, "UC-guest")):
        conn = database.connect(user)
        channel = conn.execute("INSERT INTO channels (name) VALUES ('c') RETURNING id").fetchone()
        conn.execute(
            "INSERT INTO accounts (channel_id, platform, platform_id, handle) "
            "VALUES (%s, 'youtube', %s, '@c')",
            (channel[0], platform_id),
        )
        conn.close()


def runs() -> dict[int, tuple]:
    query = "SELECT user_id, ok, message FROM job_runs WHERE job = 'videos'"
    return {user: (ok, message) for user, ok, message in sql(query)}


def problems() -> dict[int, str | None]:
    return dict(sql("SELECT user_id, problem FROM update_turns"))


def fake_videos(monkeypatch, **by_account) -> list[str]:
    """Replace YouTube. `by_account` says what happens for a platform ID, else it answers."""
    asked = []

    def channels(channel_ids, api_key):
        return {i: youtube.ChannelStats(uploads=i, subscribers=1) for i in channel_ids}

    def uploads(platform_id, api_key, page_token=None):
        if platform_id not in asked:
            asked.append(platform_id)
        if act := by_account.get(platform_id.removeprefix("UC-")):
            act()
        return [], None

    monkeypatch.setattr(youtube, "fetch_channels", channels)
    monkeypatch.setattr(youtube, "fetch_uploads_page", uploads)
    return asked


def wait_for(condition, what: str, seconds: float = 20) -> None:
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, what
        time.sleep(0.05)


@contextlib.contextmanager
def process(mode: str, url: str, marker: Path, **env):
    """A worker process, up to where it is stuck in the middle of a run."""
    child = subprocess.Popen(
        [sys.executable, str(HELPER), mode, url, str(marker)],
        env=os.environ | env,
        cwd=marker.parent,
    )
    try:
        wait_for(lambda: marker.exists() or child.poll() is not None, "the worker never got busy")
        assert child.poll() is None, "the worker stopped"
        yield child
    finally:
        child.kill()
        child.wait()


# --- One at a time ---------------------------------------------------------------------------


def test_two_workers_make_one_round_and_the_second_takes_over_a_dead_one(
    tmp_path, two_libraries, monkeypatch
):
    asked = fake_videos(monkeypatch)
    second = worker.Worker(database.APP_URL, "a-key")

    with process("tick", database.APP_URL, tmp_path / "busy") as first:
        stuck = {user for user, run in runs().items() if run == (None, None)}
        assert len(stuck) == 1
        assert second.tick() is False
        assert (asked, {user for user, run in runs().items() if run == (None, None)}) == (
            [],
            stuck,
        )
        # The lock is held through the whole run, with no transaction left open.
        assert sql(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = %s "
            "AND state = 'idle in transaction'",
            database.NAME,
        ) == [(0,)]
        first.kill()
        first.wait()

    def released() -> bool:
        return second.tick()

    wait_for(released, "the dead worker's lock was never released")

    (cut,) = stuck
    assert runs()[cut] == (False, scheduler.INTERRUPTED)
    other = {database.OWNER, GUEST} - stuck
    assert [runs()[user][0] for user in other] == [True]
    assert len(asked) == 1  # the run that was cut is not due again within the hour


def test_sigterm_records_the_run_and_stops_the_worker(tmp_path, two_libraries):
    env = {
        "VIEWFLARE_DATABASE_URL": database.URL,
        "VIEWFLARE_SECRET_KEY": Fernet.generate_key().decode(),
        "YOUTUBE_API_KEY": "a-key",
        "VIEWFLARE_DATA_DIR": str(tmp_path),
    }
    with process("run", database.URL, tmp_path / "busy", **env) as child:
        child.send_signal(signal.SIGTERM)
        assert child.wait(timeout=10) == 0

    assert list(runs().values()) == [(False, scheduler.INTERRUPTED)]
    assert sql("SELECT run_result FROM worker_state") == [("interrupted",)]


def test_a_user_being_refreshed_by_hand_is_left_alone(two_libraries, monkeypatch):
    asked = fake_videos(monkeypatch)
    with contextlib.closing(database.connect(GUEST)) as web, update_lock(web) as taken:
        assert taken
        web.execute(
            "INSERT INTO job_runs (job, started_at) VALUES ('videos', now() - interval '2h')"
        )
        worker.Worker(database.APP_URL, "a-key").tick()
        # Not marked as interrupted: somebody is really at it.
        assert runs()[GUEST] == (None, None)

    assert asked == ["UC-owner"]


# --- One user never stops the others ----------------------------------------------------------


def test_a_user_who_fails_does_not_stop_the_others(two_libraries, monkeypatch):
    def broken():
        raise RuntimeError("something odd about this library")

    fake_videos(monkeypatch, owner=broken)

    worker.Worker(database.APP_URL, "a-key").tick()

    assert runs()[GUEST][0] is True
    assert runs()[database.OWNER][0] is False
    assert problems() == {database.OWNER: "Failed: YouTube.", GUEST: None}
    assert sql("SELECT run_result, run_updated, run_failed FROM worker_state") == [("failed", 2, 1)]


def test_a_user_who_is_too_slow_is_cut_and_the_others_go_on(two_libraries, monkeypatch):
    def forever():
        while True:
            deadline.check()
            time.sleep(0.02)

    fake_videos(monkeypatch, owner=forever)

    worker.Worker(database.APP_URL, "a-key", time_limit=0.3).tick()

    assert runs() == {
        database.OWNER: (False, scheduler.TOO_SLOW),
        GUEST: (True, "Refreshed 1 YouTube account."),
    }
    assert problems() == {database.OWNER: "Took too long: YouTube.", GUEST: None}


def test_the_same_user_is_not_always_served_last():
    served_last = {
        worker.fair_order([1, 2, 3], datetime(2026, 1, 1, hour, tzinfo=UTC))[-1]
        for hour in range(3)
    }
    assert served_last == {1, 2, 3}
    assert worker.fair_order([], datetime.now(UTC)) == []


# --- What the pages say ------------------------------------------------------------------------


def test_the_status_page_tells_the_round_and_who_is_in_trouble(
    tmp_path, two_libraries, monkeypatch
):
    def broken():
        raise RuntimeError("secret figure 1234")

    fake_videos(monkeypatch, guest=broken)
    settings = Settings(database_url=database.URL, data_dir=tmp_path, youtube_api_key="a-key")

    with TestClient(create_app(settings), base_url="http://localhost") as client:
        before = client.get("/api/updates").json()
        url = client.app.state.settings.database_url
        worker.Worker(url, "a-key", client.app.state.settings).tick()
        with open_db(url, SYSTEM) as conn:
            state.beat(conn)
        page = client.get("/api/updates")

    assert (before["alive"], before["run"], before["problems"]) == (False, None, [])
    body = page.json()
    assert body["alive"] is True
    assert (body["run"]["result"], body["run"]["updated"], body["run"]["failed"]) == (
        "failed",
        2,
        1,
    )
    assert body["next_run_at"] is not None
    assert [(p["who"], p["problem"]) for p in body["problems"]] == [
        ("guest@example.com", "Failed: YouTube.")
    ]
    assert "1234" not in page.text


def test_a_guest_only_learns_that_updates_are_delayed(tmp_path, two_libraries):
    settings = Settings(database_url=database.URL, auto_refresh=True, youtube_api_key="a-key")
    with contextlib.closing(database.connect(GUEST)) as guest:
        assert scheduler.auto_refresh_status(guest, settings)["delay"] == (
            "Automatic updates are delayed."
        )
        with open_db(database.APP_URL, SYSTEM) as server:
            state.beat(server)
        assert scheduler.auto_refresh_status(guest, settings)["delay"] is None
        sql("UPDATE worker_state SET seen_at = now() - interval '6 minutes'")
        assert scheduler.auto_refresh_status(guest, settings)["delay"] is not None


# --- The process -------------------------------------------------------------------------------


def test_the_worker_waits_for_the_web_app(tmp_path):
    stopping = threading.Event()
    settings = Settings(database_url=database.URL, data_dir=tmp_path)
    threading.Timer(0.2, stopping.set).start()

    assert worker._connect(settings, stopping) is None
    assert not (tmp_path / "secret.key").exists()  # the web app creates it, never the worker


def test_the_health_check_reads_the_age_of_the_last_beat(tmp_path, monkeypatch):
    beat = tmp_path / "beat"
    monkeypatch.setattr(worker, "BEAT_FILE", beat)
    assert not worker.healthy()
    beat.touch()
    assert worker.healthy()
    os.utime(beat, (time.time() - 600, time.time() - 600))
    assert not worker.healthy()


def test_the_companion_starts_a_dead_worker_again_and_stops_it(tmp_path, monkeypatch):
    log = tmp_path / "starts"
    # Dies the first time, then lives until its input closes.
    script = (
        "import sys, pathlib; p = pathlib.Path(sys.argv[1]); n = len(p.read_text()) if "
        "p.exists() else 0; p.write_text('x' * (n + 1)); n and sys.stdin.read()"
    )
    monkeypatch.setattr(companion, "COMMAND", [sys.executable, "-c", script, str(log)])
    monkeypatch.setattr(companion, "FIRST_DELAY", 0)
    beside = companion.Companion(reload=False)

    beside.start()
    wait_for(lambda: log.exists() and log.read_text() == "xx", "not started again")
    beside.stop()

    assert beside._process.poll() == 0


@pytest.mark.parametrize(("args", "beside"), [([], True), (["web"], False)])
def test_only_the_bare_command_runs_the_worker_beside_the_web_app(monkeypatch, args, beside):
    started = []
    monkeypatch.setattr(entry.sys, "argv", ["viewflare", *args])
    monkeypatch.setattr(entry, "serve", lambda *a: None)
    monkeypatch.setattr(entry.companion.Companion, "start", lambda self: started.append(True))
    monkeypatch.setattr(entry.companion.Companion, "stop", lambda self: None)

    entry.main()

    assert bool(started) is beside
