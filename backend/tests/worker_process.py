"""A worker in a process of its own, for the tests of what only real processes show.

    worker_process.py tick <app url> <marker>     one round, then stuck storing videos
    worker_process.py run <owner url> <marker>    the worker as `python -m viewflare worker`

It never calls YouTube. In the middle of the first user's refresh, it says it is busy by
writing the marker, then hangs, checking the deadline as every real request does.
"""

import sys
import time
from pathlib import Path

import database

from viewflare.content import videos
from viewflare.core import deadline, roles
from viewflare.jobs import worker
from viewflare.platforms import youtube


def main(mode: str, url: str, marker: str) -> None:
    def stuck(*_args):
        Path(marker).write_text("busy")
        while True:
            deadline.check()
            time.sleep(0.02)

    youtube.fetch_channels = lambda ids, key: {i: youtube.ChannelStats(i, 1) for i in ids}
    youtube.fetch_uploads_page = lambda *_: ([], None)
    youtube.urlopen = None  # anything else would fail rather than leave the computer
    videos._store = stuck
    if mode == "tick":
        worker.Worker(url, "a-key").tick()
    else:
        roles.password_for = lambda _: database.APP_PASSWORD
        worker.START_DELAY_SECONDS = 0
        worker.run()


if __name__ == "__main__":
    main(*sys.argv[1:])
