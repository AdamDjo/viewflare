"""The YouTube figures one round of the worker reads for everybody at once.

Before each user's turn, the channels and videos all of them need are asked for together, 50 at
a time, through one reader. Each user's own connection says what that user needs and later
stores it: nothing about who follows what is written down or kept after the round.

Users whose hourly refresh is nearly due join those who are due, and from then on they stay
together. A library spread out to fit the quota keeps its own time.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from viewflare.channels import connections
from viewflare.content import videos, youtube_reader
from viewflare.core import deadline, limits, switch
from viewflare.core.config import Settings
from viewflare.core.db import Connection, update_lock
from viewflare.jobs import scheduler

# A refresh due this soon runs now, with the ones already due.
JOIN_WITHIN = timedelta(minutes=30)

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class SharedRead:
    """The reader of one round, and the users whose YouTube refresh is in it."""

    reader: youtube_reader.Reader | None = None
    users: frozenset[int] = frozenset()

    def of(self, user_id: int) -> youtube_reader.Reader | None:
        return self.reader if user_id in self.users else None


def _read(call: Callable[[], object], time_limit: float, stopping: threading.Event) -> None:
    try:
        with deadline.limit(time_limit, stopping):
            call()
    except deadline.OutOfTime:  # each turn then reads what is missing
        log.warning("Reading ahead for everybody took too long")


def prepare(
    for_each_user: Callable[[Callable[[Connection], None]], None],
    system: Connection,
    base: Settings | None,
    api_key: str,
    now: datetime,
    time_limit: float,
    stopping: threading.Event,
) -> SharedRead:
    """Read ahead what the refreshes of this round will ask for. Calls are counted on
    `system`, a connection for no user."""
    due: dict[int, datetime] = {}
    joining: set[int] = set()
    keys: set[str] = set()

    def look(conn: Connection) -> None:
        settings = connections.effective(conn, base) if base else None
        key = (settings.youtube_api_key if settings else "") or api_key
        # Nothing is read ahead for somebody at their limit: the server would pay for it.
        if key and switch.network_on(conn, "youtube") and not limits.paused(conn):
            at = scheduler.next_run_at(conn, now)
            due[conn.user_id] = at
            if at <= now or (
                at <= now + JOIN_WITHIN and scheduler.interval(conn) == scheduler.INTERVAL
            ):
                joining.add(conn.user_id)
            keys.add(key)  # the server's: the same for everybody

    for_each_user(look)
    if not any(at <= now for at in due.values()):
        return SharedRead()
    users = frozenset(joining)
    reader = videos.reader(system, keys.pop())
    channels: list[str] = []
    asked: list[str] = []

    def of_the_round(work: Callable[[Connection], None]) -> Callable[[Connection], None]:
        def only(conn: Connection) -> None:
            if conn.user_id not in users:
                return
            with update_lock(conn) as free:  # not while their Refresh button is at work
                if not free:
                    return
                try:  # each user has their own time, so one never takes the others'
                    with deadline.limit(time_limit, stopping):
                        work(conn)
                except deadline.OutOfTime:  # their turn reads what is missing
                    log.warning("Reading ahead for user %s took too long", conn.user_id)

        return only

    for_each_user(of_the_round(lambda conn: channels.extend(videos.channel_ids(conn))))
    _read(lambda: reader.channels(channels), time_limit, stopping)
    for_each_user(of_the_round(lambda conn: asked.extend(videos.wanted(conn, reader))))
    _read(lambda: reader.videos(asked), time_limit, stopping)
    return SharedRead(reader, users)
