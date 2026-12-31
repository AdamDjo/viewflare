"""What the worker does for one user: which updates are due, and the YouTube refresh.

Each run is written to the database, so the Videos page can say when the last one happened
and how it went. The schedule also comes from there: restarting does not refresh again before
the hour is over.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import ModuleType

from viewflare.analytics import (
    channel_analytics,
    launch_history,
    money,
    retention,
    search_terms,
    studio,
    traffic,
)
from viewflare.channels import connections, instagram, tiktok
from viewflare.content import schedule, videos, youtube_reader
from viewflare.core import deadline, limits, switch
from viewflare.core.config import Settings
from viewflare.core.db import Connection, transaction, update_lock
from viewflare.inbox import comments, emails
from viewflare.jobs import discord, state
from viewflare.platforms import discord_api

INTERVAL = timedelta(hours=1)
JOB = "videos"
# The jobs a user can have, and what the status page calls each.
JOBS = {
    JOB: "YouTube",
    instagram.JOB: "Instagram",
    tiktok.JOB: "TikTok",
    emails.JOB: "Unread emails",
    discord_api.JOB: "Discord summary",
}
# Jobs that run every hour; the Discord summary runs once a day, at its own time.
HOURLY = (JOB, instagram.JOB, tiktok.JOB, emails.JOB)
# A problem older than this is from a job that no longer runs.
PROBLEM_KEPT = timedelta(days=2)
INTERRUPTED = "ViewFlare stopped before this refresh finished."
TOO_SLOW = "ViewFlare stopped this refresh: it took too long."

log = logging.getLogger(__name__)


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def last_run(conn: Connection) -> dict | None:
    """The latest automatic refresh. `ok` and `finished_at` are None while it runs."""
    row = conn.execute(
        "SELECT started_at, finished_at, ok, message FROM job_runs WHERE user_id = "
        "viewflare_user_id() AND job = %s",
        (JOB,),
    ).fetchone()
    if row is None:
        return None
    return dict(row) | {"ok": None if row["ok"] is None else bool(row["ok"])}


def interval(conn: Connection) -> timedelta:
    """An hour; longer for libraries so large that hourly runs would outspend the daily quota,
    or their user's own limit: the day's updates are then spread over the whole day."""
    run, daily = videos.refresh_cost(conn)
    mine = limits.of_user(conn)
    budget = videos.REFRESH_BUDGET
    if mine is not None:
        budget = min(budget, mine["units"])
    return max(INTERVAL, timedelta(days=1) * run / max(run, budget - daily, 1))


def next_run_at(conn: Connection, now: datetime | None = None) -> datetime:
    """When the next automatic refresh is due, counted from the start of the last one."""
    now = now or datetime.now(UTC)
    run = last_run(conn)
    if run is None:
        return now
    wait = interval(conn)
    due = datetime.fromisoformat(run["started_at"]) + wait
    # A last run dated in the future means the clock was moved back: do not wait for it.
    return now if due > now + wait else max(due, now)


def auto_refresh_status(conn: Connection, settings: Settings) -> dict:
    """Whether stats refresh on their own, how the last automatic run went, and the next one.
    `delay` says they should but the worker has stopped."""
    settings = connections.effective(conn, settings)
    youtube_on = switch.network_on(conn, "youtube")  # the refresh told of here is YouTube's
    enabled = youtube_on and settings.auto_refresh and bool(settings.youtube_api_key)
    off_reason = None
    if not youtube_on:
        pass
    elif not enabled and not connections.is_owner(conn):  # nothing of the server's to say
        off_reason = "Automatic updates are not set up on this ViewFlare."
    elif not settings.auto_refresh:
        off_reason = "VIEWFLARE_AUTO_REFRESH is off in the .env file."
    elif not settings.youtube_api_key:
        off_reason = "Add your YouTube key in Settings, under Connections."
    delay = None
    if enabled and not state.is_alive(conn):
        delay = (
            "Automatic updates are not running. See Settings."
            if connections.is_owner(conn)
            else "Automatic updates are delayed."
        )
    # Until when the user's limit holds YouTube back; None when it does not.
    paused = youtube_on and limits.paused(conn)
    again = limits.refresh_again_at(conn)
    return {
        "enabled": enabled,
        "paused_until": limits.iso(limits.next_reset()) if paused else None,
        "refresh_again_at": None if again is None else limits.iso(again),
        "off_reason": off_reason,
        "delay": delay,
        "last_run": last_run(conn),
        "next_run_at": next_run_at(conn).strftime("%Y-%m-%dT%H:%M:%SZ") if enabled else None,
    }


def mark_interrupted(conn: Connection, message: str = INTERRUPTED) -> None:
    """Close the runs left open. Only call it while holding the user's update lock: nobody
    else can be running them then."""
    with transaction(conn):
        conn.execute(
            "UPDATE job_runs SET finished_at = %s, ok = false, message = %s "
            "WHERE user_id = viewflare_user_id() AND job = ANY(%s) AND finished_at IS NULL",
            (_iso(datetime.now(UTC)), message, list(JOBS)),
        )


def problem(conn: Connection, now: datetime) -> str | None:
    """A short reason when the last run of some job failed, for the status page. It names
    networks only: a run's message may hold what only its user should read."""
    failed = conn.execute(
        "SELECT job, message FROM job_runs WHERE user_id = viewflare_user_id() AND NOT ok "
        "AND job = ANY(%s) AND started_at > %s ORDER BY job",
        (list(JOBS), now - PROBLEM_KEPT),
    ).fetchall()
    slow = [JOBS[row["job"]] for row in failed if row["message"] == TOO_SLOW]
    other = [JOBS[row["job"]] for row in failed if row["message"] != TOO_SLOW]
    parts = [f"Failed: {', '.join(other)}."] if other else []
    parts += [f"Took too long: {', '.join(slow)}."] if slow else []
    return " ".join(parts) or None


def next_due(conn: Connection, api_key: str, now: datetime) -> datetime | None:
    """When this user's next hourly update is due; None when they have none."""
    started = conn.execute(
        "SELECT started_at FROM job_runs WHERE user_id = viewflare_user_id() AND job = ANY(%s) "
        "AND job != %s AND started_at > %s",
        (list(HOURLY), JOB, now - 2 * INTERVAL),
    ).fetchall()
    due = [max(datetime.fromisoformat(row["started_at"]) + INTERVAL, now) for row in started]
    if api_key and switch.network_on(conn, "youtube"):
        due.append(next_run_at(conn, now))
    return min(due, default=None)


def due_jobs(
    conn: Connection,
    base: Settings | None,
    api_key: str,
    now: datetime,
    shared: youtube_reader.Reader | None = None,
) -> Iterator[Callable[[], object]]:
    """Every job of this user that is due, with what runs it. Asked one at a time: whether a
    job is due is looked at after the ones before it ran. With a `shared` reader, the YouTube
    refresh runs now, along with the other users'."""
    # Google and the mailbox may have been set up in Settings since the last round.
    settings = connections.effective(conn, base) if base else None
    api_key = (settings.youtube_api_key if settings else "") or api_key
    youtube_on = api_key and switch.network_on(conn, "youtube")
    if youtube_on and (shared or next_run_at(conn, now) <= now):
        yield lambda: run_once(conn, api_key, settings, shared)
    if settings is None:
        return
    if instagram.is_due(conn, now):
        yield lambda: instagram.run_once(conn, settings)
    if tiktok.is_due(conn, settings, now):
        yield lambda: tiktok.run_once(conn, settings)
    if settings.imap_configured and emails.is_due(conn, now):
        yield lambda: emails.run_once(conn, settings)
    if settings.discord_webhook_url:
        at = connections.summary_time(connections.read_stored(conn, base))
        if discord.is_due(conn, at, now):
            yield lambda: discord.run_once(conn, settings)


def _outcome(result: videos.RefreshResult) -> tuple[bool, str]:
    total = result.refreshed + len(result.errors)
    if result.paused and not result.errors:
        return True, "YouTube updates are paused for now."
    if total == 0:
        return True, "No YouTube channel to refresh yet."
    if not result.errors:
        return True, f"Refreshed {total} YouTube {'account' if total == 1 else 'accounts'}."
    return False, f"{len(result.errors)} of {total} accounts failed: {result.errors[0]}"


@dataclass(frozen=True)
class Step:
    """One part of the YouTube refresh, after the videos: `module.sync_all` and its name."""

    name: str
    module: ModuleType
    # Needs the Google sign-in of a channel, so the settings; else the API key is enough.
    google: bool = True
    # Its logs only name the kind of error: a message could hold a private figure.
    private: bool = False


# Run in this order. A step that fails is told in the run's message, and the next one runs.
STEPS = (
    Step("Studio metrics", studio),
    Step("Traffic sources", traffic),
    Step("Comments", comments, google=False),
    Step("Retention curves", retention),
    Step("Search terms", search_terms),
    Step("Channel analytics", channel_analytics),
    Step("Launch history", launch_history),
    Step("Money", money, private=True),
    Step("Scheduled videos", schedule, private=True),
)


def _unexpected(exc: Exception) -> str:
    return f"Unexpected error ({type(exc).__name__}). See the ViewFlare logs."


def _run_step(
    step: Step,
    conn: Connection,
    api_key: str,
    settings: Settings | None,
    reader: youtube_reader.Reader,
) -> list[str]:
    """The errors of one step. The schedule must survive anything, and say what happened."""
    if step.google and (settings is None or not settings.google_configured):
        return []
    try:
        if step.google:
            return step.module.sync_all(conn, settings)
        return step.module.sync_all(conn, api_key, shared=reader)
    except Exception as exc:
        if step.private:
            log.error("%s sync failed (%s)", step.name, type(exc).__name__)
        else:
            log.exception("%s sync failed", step.name)
        return [_unexpected(exc)]


def _refresh_videos(
    conn: Connection, api_key: str, reader: youtube_reader.Reader
) -> tuple[bool, str]:
    """The videos and their public stats: whether it worked, and the run's first sentence."""
    try:
        return _outcome(videos.refresh_youtube_videos(conn, api_key, shared=reader))
    except Exception as exc:
        log.exception("Automatic refresh failed")
        return False, _unexpected(exc)


def run_once(
    conn: Connection,
    api_key: str,
    settings: Settings | None = None,
    shared: youtube_reader.Reader | None = None,
) -> bool:
    """Refresh now and record how it went. False when another refresh is already running."""
    with update_lock(conn) as taken:
        if not taken:
            return False
        _start_run(conn)
        reader = shared or videos.reader(conn, api_key)
        ok, message = _refresh_videos(conn, api_key, reader)
        for step in STEPS:
            deadline.check()
            errors = _run_step(step, conn, api_key, settings, reader)
            if errors:
                ok = False
                message += f" {step.name} failed: {errors[0]}"
        _finish_run(conn, ok, message)
    return True


def _start_run(conn: Connection) -> None:
    with transaction(conn):
        conn.execute(
            "INSERT INTO job_runs (job, started_at) VALUES (%s, %s) "
            "ON CONFLICT (user_id, job) DO UPDATE SET started_at = excluded.started_at, "
            "finished_at = NULL, ok = NULL, message = NULL",
            (JOB, _iso(datetime.now(UTC))),
        )


def _finish_run(conn: Connection, ok: bool, message: str) -> None:
    with transaction(conn):
        conn.execute(
            "UPDATE job_runs SET finished_at = %s, ok = %s, message = %s WHERE user_id = "
            "viewflare_user_id() AND job = %s",
            (_iso(datetime.now(UTC)), ok, message, JOB),
        )
