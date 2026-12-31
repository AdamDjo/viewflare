"""The YouTube quota units of one simulated day, against a fake YouTube.

    python tests/quota_day.py [--figures FILE]

The worker does one round per simulated hour. A first day settles the accounts, the second is
measured. `--figures` also writes the figures stored at the end, to compare two versions of
the code. It needs the database of `npm run db` and calls no real API.
"""

# ruff: noqa: E402 (the script finds its modules before it imports them)

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime, timedelta
from multiprocessing import get_context
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1])]

import database
import psycopg

from viewflare.core import db
from viewflare.jobs.worker import Worker
from viewflare.platforms import youtube

# Midnight in California: a quota day.
START = datetime(2026, 6, 1, 7, tzinfo=UTC)
# Videos of a simulated channel come out this far apart.
EVERY = timedelta(days=2)
COMMENTED = 30
# Per case, the channels of each user; a channel is (name, number of videos).
CASES = {
    "1 channel, 10 videos": [[("a", 10)]],
    "1 channel, 200 videos": [[("a", 200)]],
    "1 channel, 1,000 videos": [[("a", 1000)]],
    "2 users, same channel (200)": [[("a", 200)], [("a", 200)]],
    "10 users x 3 channels (100)": [
        [(f"u{user}c{index}", 100) for index in range(3)] for user in range(10)
    ],
}


class Clock(datetime):
    """`datetime`, telling the simulated time."""

    at = START

    @classmethod
    def now(cls, tz=None):
        return cls.at.astimezone(tz) if tz else cls.at.replace(tzinfo=None)


def use_simulated_time() -> None:
    for name, module in list(sys.modules.items()):
        if name.startswith("viewflare") and getattr(module, "datetime", None) is datetime:
            module.datetime = Clock


def iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


class Channel:
    """A channel whose videos gather views with time. During the measured day one video comes
    out and one is removed; the newest video gets a comment every six hours."""

    def __init__(self, name: str, videos: int) -> None:
        self.name = name
        self.channel_id = f"UC{name:_<22}"
        self.uploads = f"UU{name:_<22}"
        self.published = {
            f"{name}-{index}": START - timedelta(hours=1) - index * EVERY for index in range(videos)
        }
        self.published[f"{name}-new"] = START + timedelta(days=1, hours=6)
        self.removed = {f"{name}-{videos - 2}": START + timedelta(days=1, hours=3)}

    def listed(self) -> list[str]:
        found = [
            video
            for video, published in self.published.items()
            if published <= Clock.at and not self.removed.get(video, Clock.at) < Clock.at
        ]
        return sorted(found, key=self.published.__getitem__, reverse=True)

    def comments(self, video: str) -> int:
        number = video.rsplit("-", 1)[1]
        if number != "new" and int(number) >= COMMENTED:
            return 0
        if number == "0":
            return 1 + int((Clock.at - START).total_seconds() // (6 * 3600))
        return 1

    def views(self, video: str) -> int:
        hours = max(0.0, (Clock.at - self.published[video]).total_seconds() / 3600)
        return int(100 + hours * max(0.5, 60 / (1 + hours / 24)))


class YouTube:
    def __init__(self, channels: list[Channel]) -> None:
        self.known = channels
        self.calls: Counter[str] = Counter()

    def __call__(self, url: str, api_key: str) -> dict:
        parts = urlsplit(url)
        kind = parts.path.rsplit("/", 1)[1]
        self.calls[kind] += 1
        return getattr(self, kind)(
            {key: values[0] for key, values in parse_qs(parts.query).items()}
        )

    def channels(self, query: dict) -> dict:
        ids = query["id"].split(",")
        return {
            "items": [
                {
                    "id": channel.channel_id,
                    "contentDetails": {"relatedPlaylists": {"uploads": channel.uploads}},
                    "statistics": {"subscriberCount": "1000"},
                }
                for channel in self.known
                if channel.channel_id in ids
            ]
        }

    def playlistItems(self, query: dict) -> dict:
        channel = next(c for c in self.known if c.uploads == query["playlistId"])
        listed = channel.listed()
        start = int(query.get("pageToken", 0))
        end = start + int(query["maxResults"])
        page = {"items": [{"contentDetails": {"videoId": v}} for v in listed[start:end]]}
        if end < len(listed):
            page["nextPageToken"] = str(end)
        return page

    def videos(self, query: dict) -> dict:
        items = []
        for video in query["id"].split(","):
            channel = next(c for c in self.known if video in c.published)
            if video not in channel.listed():
                continue
            items.append(
                {
                    "id": video,
                    "snippet": {"title": video, "publishedAt": iso(channel.published[video])},
                    "contentDetails": {"duration": "PT10M"},
                    "statistics": {
                        "viewCount": str(channel.views(video)),
                        "likeCount": str(channel.views(video) // 20),
                        "commentCount": str(channel.comments(video)),
                    },
                }
            )
        return {"items": items}

    def commentThreads(self, query: dict) -> dict:
        video = query["videoId"]
        channel = next(c for c in self.known if video in c.published)
        return {
            "items": [
                {
                    "snippet": {
                        "totalReplyCount": 0,
                        "topLevelComment": {
                            "id": f"{video}-comment-{index}",
                            "snippet": {
                                "textDisplay": "How?",
                                "publishedAt": iso(channel.published[video]),
                            },
                        },
                    }
                }
                for index in range(channel.comments(video))
            ]
        }


def set_up(users: list[list[tuple[str, int]]]) -> list[int]:
    """One user for each list of channels; returns their IDs."""
    ids = []
    with db.open_db(database.URL, db.SYSTEM) as conn:
        conn.execute("DELETE FROM users")
        conn.execute("DELETE FROM api_usage")
        conn.execute("DELETE FROM worker_state")
        for number in range(len(users)):
            ids.append(
                conn.execute(
                    "INSERT INTO users (email, hashed_password, is_superuser, is_verified) "
                    "VALUES (%s, '!', %s, true) RETURNING id",
                    (f"user{number}@example.com", number == 0),
                ).fetchone()[0]
            )
    for user, channels in zip(ids, users, strict=True):
        with db.open_db(database.APP_URL, user) as conn:
            for name, videos in channels:
                channel = conn.execute(
                    "INSERT INTO channels (name) VALUES (%s) RETURNING id", (name,)
                ).fetchone()[0]
                conn.execute(
                    "INSERT INTO accounts (channel_id, platform, platform_id, url) "
                    "VALUES (%s, 'youtube', %s, 'https://example.com')",
                    (channel, Channel(name, videos).channel_id),
                )
    return ids


def figures(users: list[int]) -> dict:
    """What each user sees stored, by video."""
    found = {}
    for number, user in enumerate(users):
        with db.open_db(database.APP_URL, user) as conn:
            for row in conn.execute(
                "SELECT platform_id, title, views, likes, comments, views_24h, rising, score, "
                "removed_at IS NOT NULL AS removed FROM videos ORDER BY platform_id"
            ):
                found[f"{number}/{row['platform_id']}"] = dict(row)
            found[f"{number}/comments to answer"] = [
                row[0]
                for row in conn.execute(
                    "SELECT comment_id FROM comments_to_answer ORDER BY comment_id"
                )
            ]
    return found


def simulate(users: list[list[tuple[str, int]]]) -> tuple[int, Counter, dict]:
    """The units spent on the second day, its calls by kind, and the stored figures."""
    ids = set_up(users)
    fake = YouTube(
        [Channel(*channel) for channel in dict.fromkeys(c for user in users for c in user)]
    )
    youtube.get_json = fake
    worker = Worker(database.APP_URL, "simulated-key")
    for hour in range(48):
        Clock.at = START + timedelta(hours=hour, seconds=1)
        if hour == 24:
            fake.calls.clear()
        worker.tick()
    with db.open_db(database.URL, db.SYSTEM) as conn:
        units = conn.execute(
            "SELECT units FROM api_usage WHERE day = %s", ("2026-06-02",)
        ).fetchone()[0]
    return units, fake.calls, figures(ids)


def run_case(case: str) -> tuple[str, int, Counter, dict]:
    """One case in a process and a database of its own, so that they run side by side."""
    use_simulated_time()
    with psycopg.connect(database.ADMIN_URL, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{database.NAME}"')
    try:
        db.init_db(database.URL, app_password=database.APP_PASSWORD)
        return case, *simulate(CASES[case])
    finally:
        with psycopg.connect(database.ADMIN_URL, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{database.NAME}" WITH (FORCE)')
            admin.execute(f'DROP ROLE IF EXISTS "{database.APP_ROLE}"')


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--figures", type=Path)
    options = parser.parse_args()
    stored = {}
    print(f"{'case':32}{'units/day':>10}{'per channel':>13}  calls")
    with ProcessPoolExecutor(mp_context=get_context("spawn"), max_tasks_per_child=1) as pool:
        for case, units, calls, stored[case] in pool.map(run_case, CASES):
            channels = sum(len(user) for user in CASES[case])
            print(f"{case:32}{units:>10}{units / channels:>13.1f}  {dict(sorted(calls.items()))}")
    if options.figures:
        options.figures.write_text(json.dumps(stored, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
