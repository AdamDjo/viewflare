"""The worker: the process that does what is scheduled, beside the web app.

`python -m viewflare worker` runs it. Every minute it erases what is due to be erased, then
fetches what is due for each user, one user after the other, each on a connection of their own
that only sees their data.

Several may run: one holds the worker's lock and does the round, the others wait for it to
die. A user's update also has a lock, shared with the web app's Refresh button. Both are
PostgreSQL's, so they are released when the process that holds them stops.

It applies no migration and never connects as the owner of the database: it waits for the web
app to have done both, then signs in with the app's own login, derived from the secret key.
"""

from __future__ import annotations

import dataclasses
import logging
import os
import signal
import tempfile
import threading
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from viewflare.accounts import attempts, erasure
from viewflare.analytics import studio
from viewflare.channels import connections, revocations
from viewflare.core import deadline, erasures, limits, roles
from viewflare.core.config import Settings, load_settings
from viewflare.core.db import (
    MIGRATIONS,
    SYSTEM,
    Connection,
    open_db,
    try_lock,
    update_lock,
)
from viewflare.core.vault import read_key
from viewflare.jobs import google_sync, scheduler, shared_reads, state

# How often the clock is checked. Short waits keep the schedule right after the computer sleeps.
TICK_SECONDS = 15
# A first round shortly after start, once the web app is serving.
START_DELAY_SECONDS = 5
# How often the worker says it is alive, apart from the rounds, which can be long.
BEAT_SECONDS = 15
# One user's updates get this long in a round; what is left is still due at the next one.
USER_TIME_LIMIT = 10 * 60
# How often Google is asked about a connection it refused.
CONFIRM_EVERY = timedelta(hours=1)
LOCK = "viewflare.worker"
# Touched at each beat: the health check of the container reads its age.
BEAT_FILE = Path(tempfile.gettempdir()) / "viewflare-worker.beat"

# How often Google is asked about connections it has not refused.
CHECK_ALL_EVERY = timedelta(days=1)

log = logging.getLogger(__name__)


def fair_order(users: list[int], now: datetime) -> list[int]:
    """The same users, starting further on every hour: nobody is always served last."""
    if not users:
        return users
    start = int(now.timestamp() // 3600) % len(users)
    return users[start:] + users[:start]


def turn_order(users: list[int], used: dict[int, int], now: datetime) -> list[int]:
    """Whoever used least today first, so a tight day runs out on those who used most; equals
    take turns."""
    return sorted(fair_order(users, now), key=used.__getitem__)


class Worker:
    def __init__(
        self,
        database_url: str,
        api_key: str = "",
        settings: Settings | None = None,
        time_limit: float = USER_TIME_LIMIT,
    ) -> None:
        self.database_url = database_url
        self.api_key = api_key
        self.settings = settings
        self.time_limit = time_limit
        self.stopping = threading.Event()
        self._confirmed_at: datetime | None = None
        self._checked_all_at: datetime | None = None

    def tick(self, *, refresh: bool = True) -> bool:
        """One round: erase what is due, then (with `refresh`) update what is due for each
        user. False when another worker is doing the round."""
        with open_db(self.database_url, SYSTEM) as conn, try_lock(conn, LOCK) as taken:
            if not taken:
                return False
            state.mark_cut_run(conn)
            self._erase_what_is_due()
            self._round(conn, refresh)
        return True

    def erase(self, now: datetime | None = None) -> None:
        """What has a date: removed guests after 7 days, figures read through a withdrawn
        access after 7 days, and the sign-ins still to revoke. It runs even with the automatic
        refresh off."""
        now = now or datetime.now(UTC)
        erasure.erase_removed_guests(self.settings, now)
        with open_db(self.database_url, SYSTEM) as conn:
            revocations.attempt(conn, self.settings, now=now)
            erasures.prune(conn, now)
            attempts.prune(conn, now)
        ask = self._confirmed_at is None or abs(now - self._confirmed_at) >= CONFIRM_EVERY
        if ask:
            self._confirmed_at = now
        everyone = (
            self._checked_all_at is None or abs(now - self._checked_all_at) >= CHECK_ALL_EVERY
        )
        if everyone:
            self._checked_all_at = now

        def forget(conn: Connection) -> None:
            studio.erase_withdrawn(conn, now)
            if not (ask or everyone):
                return
            settings = connections.effective(conn, self.settings)
            try:  # a Google that does not answer must not hold the updates of everyone
                with update_lock(conn) as taken, deadline.limit(self.time_limit, self.stopping):
                    if not taken:
                        return
                    studio.confirm_withdrawals(conn, settings, everyone=everyone)
            except deadline.OutOfTime:
                log.warning("Asking Google about user %s took too long", conn.user_id)

        # Removed guests too: the 7 days of a withdrawn access may end before theirs.
        self._for_each_user(forget, removed_too=True)

    def _erase_what_is_due(self) -> None:
        if self.settings is not None:
            try:
                self.erase()
            except Exception:  # tried again at the next round
                log.exception("The erasures due could not run")

    def _round(self, conn: Connection, refresh: bool) -> None:
        updated = failed = 0

        def starting() -> None:
            if not updated:  # the round counts from its first job
                state.start_run(conn)

        def turn(mine: Connection) -> None:
            nonlocal updated, failed
            ran, problem = self._turn(mine, refresh, starting, together)
            updated += ran
            failed += ran and problem is not None

        try:
            together = self._read_ahead(conn) if refresh else shared_reads.SharedRead()
            self._for_each_user(turn)
        except deadline.Stopped:
            state.mark_cut_run(conn)
            raise
        if updated:
            state.finish_run(conn, updated, failed)

    def _read_ahead(self, conn: Connection) -> shared_reads.SharedRead:
        try:
            return shared_reads.prepare(
                self._for_each_user,
                conn,
                self.settings,
                self.api_key,
                datetime.now(UTC),
                self.time_limit,
                self.stopping,
            )
        except deadline.Stopped:
            raise
        except Exception:  # each user's turn then reads for itself
            log.exception("Could not read ahead for everybody")
            return shared_reads.SharedRead()

    def _for_each_user(
        self, work: Callable[[Connection], None], *, removed_too: bool = False
    ) -> None:
        """Run `work` for every user, each on a connection of their own. What fails for one
        never stops the others. Raises `deadline.Stopped` rather than leave some out."""
        with open_db(self.database_url, SYSTEM) as conn:
            users = [
                row["id"]
                for row in conn.execute(
                    "SELECT id FROM users WHERE is_active OR %s ORDER BY is_superuser DESC, id",
                    (removed_too,),
                )
            ]
            used = limits.used_by(conn, users)
        for user_id in turn_order(users, used, datetime.now(UTC)):
            if self.stopping.is_set():
                raise deadline.Stopped
            try:
                with self._as(user_id) as conn:
                    work(conn)
            except Exception:  # a locked database, or a fault in one user's data
                log.exception("Automatic update could not run for user %s", user_id)

    def _as(self, user_id: int) -> AbstractContextManager[Connection]:
        return open_db(self.database_url, user_id)

    def _turn(
        self,
        conn: Connection,
        refresh: bool,
        starting: Callable[[], object],
        together: shared_reads.SharedRead,
    ) -> tuple[bool, str | None]:
        """One user's updates. Returns whether anything ran, and what failed, if anything.
        `starting` is called before the first job."""
        with update_lock(conn) as taken:
            if not taken:  # their Refresh button, at work
                return False, None
            scheduler.mark_interrupted(conn)
            now = datetime.now(UTC)
            ran, crash = False, None
            try:
                with deadline.limit(self.time_limit, self.stopping):
                    settings = connections.effective(conn, self.settings) if self.settings else None
                    if google_sync.enabled(conn, settings):
                        account = google_sync.due_account(conn, now)
                        if account:
                            starting()
                            ran = True
                            api_key = settings.youtube_api_key or self.api_key
                            google_sync.run(conn, settings, api_key, now, account)
                        studio.retry_reporting(conn, settings, now)
                    if refresh:
                        reader = together.of(conn.user_id)
                        jobs = scheduler.due_jobs(conn, self.settings, self.api_key, now, reader)
                        for run in jobs:
                            deadline.check()
                            if not ran:
                                starting()
                                ran = True
                            run()
            except deadline.OutOfTime:
                log.warning("The update of user %s took too long", conn.user_id)
                scheduler.mark_interrupted(conn, scheduler.TOO_SLOW)
            except deadline.Stopped:
                scheduler.mark_interrupted(conn)
                raise
            except Exception as exc:  # recorded for the owner, and the next user goes on
                log.exception("Automatic update failed for user %s", conn.user_id)
                scheduler.mark_interrupted(conn, f"Unexpected error ({type(exc).__name__}).")
                crash = f"Unexpected error ({type(exc).__name__})."
            problem = crash or scheduler.problem(conn, datetime.now(UTC))
            state.record_turn(
                conn,
                problem,
                self._next_due(conn) if refresh else None,
                studio.next_figures_erasure(conn),
            )
            return ran, problem

    def _next_due(self, conn: Connection) -> datetime | None:
        settings = connections.effective(conn, self.settings) if self.settings else None
        api_key = (settings.youtube_api_key if settings else "") or self.api_key
        return scheduler.next_due(conn, api_key, datetime.now(UTC))

    # --- The process ----------------------------------------------------------------------

    def run_forever(self) -> None:
        """Rounds until `stopping` is set."""
        refresh = self.settings is None or self.settings.auto_refresh
        beating = threading.Thread(target=self._beat, name="heartbeat", daemon=True)
        beating.start()
        delay = START_DELAY_SECONDS
        while not self.stopping.wait(delay):
            delay = TICK_SECONDS
            try:
                self.tick(refresh=refresh)
            except deadline.Stopped:
                break
            except Exception:  # an unreachable database: try again at the next round
                log.exception("The automatic updates could not run")
        beating.join(timeout=5)

    def _beat(self) -> None:
        while True:
            try:
                with open_db(self.database_url, SYSTEM) as conn:
                    state.beat(conn)
                BEAT_FILE.touch()
            except Exception as exc:  # the health check then says so
                log.warning("Could not record that the worker is alive (%s)", type(exc).__name__)
            if self.stopping.wait(BEAT_SECONDS):
                return


def healthy() -> bool:
    """Whether the worker of this container was alive a moment ago."""
    try:
        return time.time() - BEAT_FILE.stat().st_mtime < 4 * BEAT_SECONDS
    except OSError:
        return False


def _connect(settings: Settings, stopping: threading.Event) -> Settings | None:
    """The settings to work with, once the web app has set up the database and the secret
    key; None when asked to stop first."""
    waited = 0
    while not stopping.is_set():
        try:
            key = settings.secret_key or read_key(settings.data_dir)
            if not key:
                reason = "there is no secret key yet"
            else:
                url = roles.app_url(settings.database_url, roles.password_for(key))
                with open_db(url, SYSTEM) as conn:
                    roles.require_confined(conn)
                    latest = MIGRATIONS[-1].name
                    query = "SELECT viewflare_has_migration(%s)"
                    if conn.execute(query, (latest,)).fetchone()[0]:
                        return dataclasses.replace(settings, secret_key=key, database_url=url)
                reason = "the database is not up to date yet"
        except Exception as exc:  # no database, no login or no function yet
            reason = f"the database does not answer ({type(exc).__name__})"
        if waited % 30 == 0:
            log.info("Waiting for the web app: %s.", reason)
        waited += 2
        stopping.wait(2)
    return None


def _stop_with_parent(stopping: threading.Event) -> None:
    # Read below `sys.stdin`, whose lock a thread still reading would hold at exit.
    while os.read(0, 1024):
        pass
    stopping.set()


def run(*, with_parent: bool = False) -> None:
    """Run the worker until SIGTERM or Ctrl+C; `with_parent` also stops it when the process
    that started it closes its input, so when that one is gone."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    stopping = threading.Event()
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: stopping.set())
    if with_parent:
        threading.Thread(target=_stop_with_parent, args=(stopping,), daemon=True).start()
    settings = _connect(load_settings(), stopping)
    if settings is None:
        return
    worker = Worker(settings.database_url, settings.youtube_api_key, settings)
    worker.stopping = stopping
    log.info("Automatic updates running.")
    worker.run_forever()
    log.info("Automatic updates stopped.")
