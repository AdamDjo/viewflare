"""A worker in a process of its own, for the tests of what only real processes show.

    worker_process.py tick <app url> <marker>     one round, then stuck in YouTube
    worker_process.py run <owner url> <marker>    the worker as `python -m viewflare worker`

It never calls YouTube: the fake says it is busy by writing the marker, then hangs, checking
the deadline as every real request does.
"""

import sys
import time
from pathlib import Path

import database

from viewflare.core import deadline, roles
from viewflare.jobs import worker
from viewflare.platforms import youtube


def main(mode: str, url: str, marker: str) -> None:
    def stuck(*_args):
        Path(marker).write_text("busy")
        while True:
            deadline.check()
            time.sleep(0.02)

    youtube.fetch_videos = stuck
    if mode == "tick":
        worker.Worker(url, "a-key").tick()
    else:
        roles.password_for = lambda _: database.APP_PASSWORD
        worker.START_DELAY_SECONDS = 0
        worker.run()


if __name__ == "__main__":
    main(*sys.argv[1:])
