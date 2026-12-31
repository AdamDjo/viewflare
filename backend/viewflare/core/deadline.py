"""When background work must end: its time is up, or the worker was asked to stop.

A thread cannot be interrupted safely, so the work checks: before each call to a platform and
between its steps. A run then ends at most one network timeout after its limit.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar


class Stopped(BaseException):
    """The work must end now.

    Not an `Exception`, on purpose: the syncs keep the error of one account and go on with the
    next, and none of those handlers may swallow this.
    """


class OutOfTime(Stopped):
    """The time limit is over."""


_limit: ContextVar[tuple[float, threading.Event | None] | None] = ContextVar("limit", default=None)


@contextmanager
def limit(seconds: float, stop: threading.Event | None = None) -> Iterator[None]:
    """Give the work of this block `seconds`, and end it early once `stop` is set."""
    token = _limit.set((time.monotonic() + seconds, stop))
    try:
        yield
    finally:
        _limit.reset(token)


def check() -> None:
    """Raise when the work must end. Does nothing outside a `limit` block."""
    current = _limit.get()
    if current is None:
        return
    end, stop = current
    if stop is not None and stop.is_set():
        raise Stopped
    if time.monotonic() >= end:
        raise OutOfTime
