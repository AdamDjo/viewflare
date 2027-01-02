"""Without Docker, the web app starts the worker itself, so updates and erasures are never
silently missing: one command still runs everything, and both write to the same terminal.

The worker is a process of its own. It is started again if it stops, and on a code change in
development. It stops when the web app does, which closes its input.
"""

from __future__ import annotations

import logging
import subprocess
import sys
import threading
import time
from pathlib import Path

PACKAGE = Path(__file__).parents[1]
COMMAND = [sys.executable, "-m", "viewflare", "worker", "--with-parent"]
# A worker that keeps stopping is started again less and less often.
FIRST_DELAY, LONGEST_DELAY = 2, 60
# How long it gets to close the update it is running.
STOP_SECONDS = 40

log = logging.getLogger(__name__)


def _code_changed_at() -> float:
    return max(path.stat().st_mtime for path in PACKAGE.rglob("*.py"))


class Companion:
    def __init__(self, *, reload: bool) -> None:
        self.reload = reload
        self._stop = threading.Event()
        self._process: subprocess.Popen | None = None
        self._thread = threading.Thread(target=self._keep_running, name="companion", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=STOP_SECONDS + 5)

    def _keep_running(self) -> None:
        delay = FIRST_DELAY
        while not self._stop.is_set():
            code, started = _code_changed_at(), time.monotonic()
            self._process = subprocess.Popen(COMMAND, stdin=subprocess.PIPE)
            changed = False
            while not self._stop.wait(1) and self._process.poll() is None:
                changed = self.reload and _code_changed_at() != code
                if changed:
                    break
            if self._stop.is_set() or changed:
                self._end()
                continue
            if time.monotonic() - started > LONGEST_DELAY:
                delay = FIRST_DELAY
            print(f"The automatic updates stopped. Starting them again in {delay} s.", flush=True)
            self._stop.wait(delay)
            delay = min(delay * 2, LONGEST_DELAY)

    def _end(self) -> None:
        self._process.stdin.close()
        try:
            self._process.wait(STOP_SECONDS)
        except subprocess.TimeoutExpired:
            log.warning("The automatic updates did not stop in time.")
            self._process.kill()
            self._process.wait()
