"""Suggest a publishing window from a channel's recorded first-day views."""

from collections import defaultdict
from collections.abc import Sequence
from statistics import median
from typing import Protocol

from viewflare.analytics import launches
from viewflare.content.history import DAY, HOUR

FEATURE = "publishing_time"
WINDOW_HOURS = 4
MIN_LAUNCHES = 3
MIN_GAP = 10
MIN_LIFT = 0.20


class Video(launches.Video, Protocol):
    account_id: int
    duration: int | None


def recommend(videos: Sequence[Video], now: int) -> dict:
    """Compare four-hour UTC windows within the same account and video format."""
    groups: dict[tuple[int, bool], dict[int, list[int]]] = defaultdict(lambda: defaultdict(list))
    for video in videos:
        if video.duration is None or now - video.published < DAY:
            continue
        views = launches.views_at(video, DAY)
        if views is not None:
            hour = video.published % DAY // HOUR
            start = hour // WINDOW_HOURS * WINDOW_HOURS
            groups[video.account_id, video.is_short][start].append(views)

    enough_history = False
    candidates = []
    for (_, is_short), windows in groups.items():
        sampled = {hour: views for hour, views in windows.items() if len(views) >= MIN_LAUNCHES}
        if len(sampled) < 2:
            continue
        enough_history = True
        for start, views in sampled.items():
            others = [value for hour, group in sampled.items() if hour != start for value in group]
            typical = median(views)
            elsewhere = median(others)
            gap = typical - elsewhere
            if gap < max(MIN_GAP, elsewhere * MIN_LIFT):
                continue
            result = {
                "status": "recommended",
                "start_hour": start,
                "end_hour": (start + WINDOW_HOURS) % 24,
                "format": "shorts" if is_short else "long",
                "views": typical,
                "launches": len(views),
                "other_views": elsewhere,
                "other_launches": len(others),
            }
            candidates.append((gap / max(elsewhere, MIN_GAP), len(views), -start, result))

    if candidates:
        return max(candidates, key=lambda candidate: candidate[:3])[3]
    return {"status": "no_clear_window" if enough_history else "insufficient_history"}
