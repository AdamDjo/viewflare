"""Launch alert: a new video's first 24 hours against the channel's usual launch.

A video is compared with the earlier videos of the same channel and the same format (Shorts
and long videos launch very differently) at the same age, read from the stored history. With
fewer than MIN_PEERS such launches there is no reliable average: the previous launch is the
reference, and the alert says so. Only a launch clearly above or below gets an alert.

Reads stored data only: it never calls a platform.
"""

from __future__ import annotations

from dataclasses import dataclass
from statistics import median
from typing import Protocol

from viewflare import history
from viewflare.history import DAY, HOUR

FEATURE = "launch_alert"

# Younger than this, a handful of views swings the comparison too much.
MIN_AGE = 6 * HOUR
# The alert compares the first 24 hours and stays visible one more day.
MEASURE_AGE = DAY
MAX_AGE = 2 * DAY
# A channel needs this many earlier launches for an average; below it, the previous one.
MIN_PEERS = 5
# The average is the median of the most recent launches, so an old era does not weigh in.
RECENT_PEERS = 10
ABOVE = 2.0
BELOW = 0.5
# With tens of views, 3 against 1 is not a signal: the gap must be at least this many views.
MIN_GAP = 10


class Video(Protocol):
    id: int
    channel_id: int
    platform_id: str
    title: str
    published: int
    views: int | None
    synced: int
    points: list[tuple[int, int]]

    @property
    def is_short(self) -> bool: ...


@dataclass(frozen=True)
class Launch:
    video_id: int
    above: bool
    # The age the launch was measured at, in seconds (at most MEASURE_AGE).
    age: int
    views: int
    usual: int
    # How many earlier launches `usual` comes from; 1 means the previous video.
    peers: int

    @property
    def from_previous(self) -> bool:
        return self.peers == 1


def _views_at(video: Video, age: int) -> int | None:
    """A video's views when it was `age` seconds old, or None if its history has no snapshot
    close enough. A video tracked from its first day had no views when it came out."""
    points = video.points
    if points and 0 < points[0][0] - video.published <= DAY:
        points = [(video.published, 0), *points]
    return history._views_at_age(
        [t - video.published for t, _ in points], [v for _, v in points], age
    )


def _measure(video: Video, now: int) -> tuple[int, int] | None:
    """(age, views) of a launch to judge: fresh numbers, between MIN_AGE and MAX_AGE old."""
    if video.views is None or now - video.synced > history.STALE_AFTER:
        return None
    if not MIN_AGE <= now - video.published < MAX_AGE:
        return None
    age = video.synced - video.published
    if age <= MEASURE_AGE:
        return age, video.views
    views = _views_at(video, MEASURE_AGE)
    return None if views is None else (MEASURE_AGE, views)


def judge(video: Video, earlier: list[Video], now: int) -> Launch | None:
    """The alert for one launch, against the channel's `earlier` videos; None when the launch
    is near usual or there is nothing to compare with (a first video)."""
    measured = _measure(video, now)
    if measured is None:
        return None
    age, views = measured
    found = [
        value
        for other in sorted(earlier, key=lambda v: -v.published)
        if other.published < video.published
        and other.is_short == video.is_short
        and (value := _views_at(other, age)) is not None
    ]
    if not found:
        return None
    reference = found[:RECENT_PEERS] if len(found) >= MIN_PEERS else found[:1]
    usual = round(median(reference))
    if abs(views - usual) < MIN_GAP:
        return None
    if views >= ABOVE * usual:
        above = True
    elif views <= BELOW * usual:
        above = False
    else:
        return None
    return Launch(video.id, above, age, views, usual, len(reference))


def find(videos: list[Video], now: int, off: set[int] = frozenset()) -> dict[int, Launch]:
    """The launch alerts of the channels where the feature is on, by video ID."""
    by_channel: dict[int, list[Video]] = {}
    for video in videos:
        by_channel.setdefault(video.channel_id, []).append(video)
    alerts = {}
    for channel_id, group in by_channel.items():
        if channel_id in off:
            continue
        for video in group:
            if (launch := judge(video, group, now)) is not None:
                alerts[video.id] = launch
    return alerts


def _count(value: int, noun: str) -> str:
    return f"{value:,} {noun}{'' if value == 1 else 's'}"


def _span(launch: Launch) -> str:
    hours = max(1, launch.age // HOUR)
    return "first 24 h" if launch.age >= MEASURE_AGE else f"first {hours} h"


def describe(launch: Launch, video: Video) -> dict:
    """The words of an alert, shared by the Today list and the Discord summary."""
    side = "above" if launch.above else "below"
    if launch.from_previous:
        reference = (
            f"your previous video: {launch.usual:,} at that age · "
            f"no average before {MIN_PEERS} videos"
        )
    else:
        reference = f"usually {launch.usual:,} at that age"
    detail = f"{_count(launch.views, 'view')} in its {_span(launch)} · {reference}"
    if video.is_short:
        detail = f"Short · {detail}"
    if launch.above:
        action = {
            "label": "Share it now",
            "href": f"https://www.youtube.com/watch?v={video.platform_id}",
        }
        advice = "Share it while it runs."
    else:
        action = {
            "label": "Check title & thumbnail",
            "href": f"https://studio.youtube.com/video/{video.platform_id}/edit",
        }
        advice = "Check the title and thumbnail now, while it is early."
    return {
        "kind": f"launch_{side}",
        "title": f"“{video.title}” is launching {side} your usual videos",
        "detail": detail,
        "advice": advice,
        "action": action,
    }
