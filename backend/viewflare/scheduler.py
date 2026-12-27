"""The automatic refresh: while ViewFlare runs, video stats are fetched every hour.

Each run is written to the database, so the Videos page can say when the last one happened
and how it went. The schedule also comes from there: restarting the app does not refresh
again before the hour is over.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

from viewflare import (
    comments,
    connections,
    discord,
    emails,
    instagram,
    studio,
    switch,
    tiktok,
    traffic,
    videos,
)
from viewflare.config import Settings
from viewflare.db import connect

INTERVAL = timedelta(hours=1)
# How often the clock is checked. Short waits keep the schedule right after the computer sleeps.
TICK_SECONDS = 60
# A first check shortly after start, once the app is serving.
START_DELAY_SECONDS = 5
JOB = "videos"

log = logging.getLogger(__name__)


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def last_run(conn: sqlite3.Connection) -> dict | None:
    """The latest automatic refresh. `ok` and `finished_at` are None while it runs."""
    row = conn.execute(
        "SELECT started_at, finished_at, ok, message FROM job_runs WHERE job = ?", (JOB,)
    ).fetchone()
    if row is None:
        return None
    return dict(row) | {"ok": None if row["ok"] is None else bool(row["ok"])}


def interval(conn: sqlite3.Connection) -> timedelta:
    """An hour; longer for libraries so large that hourly runs would outspend the daily quota."""
    return max(INTERVAL, timedelta(days=1) * videos.refresh_cost(conn) / videos.REFRESH_BUDGET)


def next_run_at(conn: sqlite3.Connection, now: datetime | None = None) -> datetime:
    """When the next automatic refresh is due, counted from the start of the last one."""
    now = now or datetime.now(UTC)
    run = last_run(conn)
    if run is None:
        return now
    wait = interval(conn)
    due = datetime.fromisoformat(run["started_at"]) + wait
    # A last run dated in the future means the clock was moved back: do not wait for it.
    return now if due > now + wait else max(due, now)


def mark_interrupted(conn: sqlite3.Connection) -> None:
    """Close a run left open by an app that stopped in the middle of it."""
    with conn:
        conn.execute(
            "UPDATE job_runs SET finished_at = ?, ok = 0, "
            "message = 'ViewFlare stopped before this refresh finished.' "
            "WHERE job IN (?, ?, ?, ?, ?) AND finished_at IS NULL",
            (_iso(datetime.now(UTC)), JOB, emails.JOB, discord.JOB, instagram.JOB, tiktok.JOB),
        )


def _outcome(result: videos.RefreshResult) -> tuple[bool, str]:
    total = result.refreshed + len(result.errors)
    if total == 0:
        return True, "No YouTube channel to refresh yet."
    if not result.errors:
        return True, f"Refreshed {total} YouTube {'account' if total == 1 else 'accounts'}."
    return False, f"{len(result.errors)} of {total} accounts failed: {result.errors[0]}"


def run_once(conn: sqlite3.Connection, api_key: str, settings: Settings | None = None) -> bool:
    """Refresh now and record how it went. False when another refresh is already running."""
    previous = last_run(conn)
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO job_runs (job, started_at) VALUES (?, ?)",
            (JOB, _iso(datetime.now(UTC))),
        )
    try:
        ok, message = _outcome(videos.refresh_youtube_videos(conn, api_key))
        if settings is not None and settings.google_configured:
            studio_errors = studio.sync_all(conn, settings)
            if studio_errors:
                ok = False
                message += f" Studio metrics failed: {studio_errors[0]}"
            traffic_errors = traffic.sync_all(conn, settings)
            if traffic_errors:
                ok = False
                message += f" Traffic sources failed: {traffic_errors[0]}"
        comment_errors = comments.sync_all(conn, api_key)
        if comment_errors:
            ok = False
            message += f" Comments failed: {comment_errors[0]}"
        if settings is not None and settings.google_configured:
            # Imported here so this job does not edit the shared import line above.
            from viewflare import retention

            retention_errors = retention.sync_all(conn, settings)
            if retention_errors:
                ok = False
                message += f" Retention curves failed: {retention_errors[0]}"
    except videos.RefreshRunning:
        # Someone clicked "Refresh videos": put the record back and try again at the next tick.
        with conn:
            if previous is None:
                conn.execute("DELETE FROM job_runs WHERE job = ?", (JOB,))
            else:
                conn.execute(
                    "UPDATE job_runs SET started_at = ?, finished_at = ?, ok = ?, message = ? "
                    "WHERE job = ?",
                    (*(previous[k] for k in ("started_at", "finished_at", "ok", "message")), JOB),
                )
        return False
    except Exception as exc:  # the schedule must survive anything, and say what happened
        log.exception("Automatic refresh failed")
        ok, message = False, f"Unexpected error ({type(exc).__name__}). See the ViewFlare logs."
    if settings is not None and settings.google_configured:
        # Imported here so this job does not edit the shared import line above.
        from viewflare import search_terms

        try:
            search_errors = search_terms.sync_all(conn, settings)
        except Exception as exc:  # the schedule must survive anything
            log.exception("Search terms sync failed")
            search_errors = [f"Unexpected error ({type(exc).__name__}). See the ViewFlare logs."]
        if search_errors:
            ok = False
            message += f" Search terms failed: {search_errors[0]}"
    if settings is not None and settings.google_configured:
        # Imported here so this job does not edit the shared import line above.
        from viewflare import channel_analytics

        try:
            analytics_errors = channel_analytics.sync_all(conn, settings)
        except Exception as exc:  # the schedule must survive anything
            log.exception("Channel analytics sync failed")
            analytics_errors = [f"Unexpected error ({type(exc).__name__}). See the ViewFlare logs."]
        if analytics_errors:
            ok = False
            message += f" Channel analytics failed: {analytics_errors[0]}"
    if settings is not None and settings.google_configured:
        # Imported here so this job does not edit the shared import line above.
        from viewflare import launch_history

        try:
            launch_errors = launch_history.sync_all(conn, settings)
        except Exception as exc:  # the schedule must survive anything
            log.exception("Launch history sync failed")
            launch_errors = [f"Unexpected error ({type(exc).__name__}). See the ViewFlare logs."]
        if launch_errors:
            ok = False
            message += f" Launch history failed: {launch_errors[0]}"
    if settings is not None and settings.google_configured:
        # Imported here so this job does not edit the shared import line above.
        from viewflare import money

        try:
            money_errors = money.sync_all(conn, settings)
        except Exception as exc:  # the schedule must survive anything
            log.error("Money sync failed (%s)", type(exc).__name__)  # no figure in the logs
            money_errors = [f"Unexpected error ({type(exc).__name__}). See the ViewFlare logs."]
        if money_errors:
            ok = False
            message += f" Money failed: {money_errors[0]}"
    if settings is not None and settings.google_configured:
        # Imported here so this job does not edit the shared import line above.
        from viewflare import schedule

        try:
            schedule_errors = schedule.sync_all(conn, settings)
        except Exception as exc:  # the schedule must survive anything
            log.error("Scheduled videos sync failed (%s)", type(exc).__name__)
            schedule_errors = [f"Unexpected error ({type(exc).__name__}). See the ViewFlare logs."]
        if schedule_errors:
            ok = False
            message += f" Scheduled videos failed: {schedule_errors[0]}"
    with conn:
        conn.execute(
            "UPDATE job_runs SET finished_at = ?, ok = ?, message = ? WHERE job = ?",
            (_iso(datetime.now(UTC)), ok, message, JOB),
        )
    return True


class AutoRefresh:
    """Runs `run_once` on a background thread whenever the hour is up."""

    def __init__(self, db_path: Path, api_key: str = "", settings: Settings | None = None):
        self.db_path = db_path
        self.api_key = api_key
        self.settings = settings
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="auto-refresh", daemon=True)

    def start(self) -> None:
        conn = connect(self.db_path)
        try:
            mark_interrupted(conn)
        finally:
            conn.close()
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        # A refresh in progress is not waited for: its writes are transactions.
        self._thread.join(timeout=5)

    def tick(self) -> None:
        """Refresh if the next automatic run is due."""
        conn = connect(self.db_path)
        try:
            now = datetime.now(UTC)
            # Google and the mailbox may have been set up in Settings since the last tick.
            settings = connections.effective(conn, self.settings) if self.settings else None
            api_key = (settings.youtube_api_key if settings else "") or self.api_key
            if api_key and switch.network_on(conn, "youtube") and next_run_at(conn, now) <= now:
                run_once(conn, api_key, settings)
            if settings is not None and instagram.is_due(conn, now):
                instagram.run_once(conn, settings)
            if settings is not None and tiktok.is_due(conn, settings, now):
                tiktok.run_once(conn, settings)
            if settings is not None and settings.imap_configured and emails.is_due(conn, now):
                emails.run_once(conn, settings)
            if settings is not None and settings.discord_webhook_url:
                at = connections.summary_time(connections.read_stored(conn, self.settings))
                if discord.is_due(conn, at, now):
                    discord.run_once(conn, settings)
        finally:
            conn.close()

    def _loop(self) -> None:
        delay = START_DELAY_SECONDS
        while not self._stop.wait(delay):
            delay = TICK_SECONDS
            try:
                self.tick()
            except Exception:  # a locked or unreadable database: try again at the next tick
                log.exception("Automatic refresh could not run")
