"""How a channel is doing, in one or two words with the reason.

A channel is only ever compared with its own past: a Shorts channel and a long-video channel
have nothing to say to each other.
"""

from __future__ import annotations

from datetime import date, timedelta
from statistics import median

# A change within this share of the period before reads as steady.
STEADY = 0.15
# Below this many views in both periods, a percentage is noise.
MIN_VIEWS = 50
# A channel needs this many videos before it has a "normal" to compare with.
MIN_VIDEOS = 3

# A period that grew can end in a fall. Its last RECENT_DAYS all under DROP of a usual day
# of the days before them is a fall, not the ups and downs of one day; a usual day under
# MIN_DAILY_VIEWS is too small to say anything.
RECENT_DAYS = 3
DROP = 0.5
MIN_DAILY_VIEWS = 20
# Without a new video for this long, that is the news: a weekly channel has missed two.
SILENT_DAYS = 14

NO_YOUTUBE = "No YouTube"
SLOWING_LATELY = "Slowing lately"
NO_NEW_VIDEO = "No new video"
TOO_EARLY = "Too early"
QUIET = "Quiet"
SLOWING = "Slowing"
STEADY_WORD = "Steady"
GROWING = "Growing"

# The order of the channel list: what needs attention first.
ORDER = (
    SLOWING,
    SLOWING_LATELY,
    NO_NEW_VIDEO,
    QUIET,
    STEADY_WORD,
    GROWING,
    TOO_EARLY,
    NO_YOUTUBE,
)


def of(
    *,
    videos: int,
    current: int | None,
    previous: int | None,
    covered: bool,
    days: int,
    ready: date | None = None,
) -> tuple[str, str]:
    """The word and its reason, from the views of the last `days` and of the `days` before.
    `covered` is False when the history does not reach over both periods, and `ready` is the
    day it will, when that is still to come."""
    if videos < MIN_VIDEOS:
        return TOO_EARLY, f"{videos} of the {MIN_VIDEOS} videos needed to compare."
    if not covered or current is None or previous is None:
        when = f" Possible from {ready:%b} {ready.day}." if ready else ""
        return TOO_EARLY, f"Not enough history to compare {days} days yet.{when}"
    if current < MIN_VIEWS and previous < MIN_VIEWS:
        return QUIET, f"Under {MIN_VIEWS} views in these {days} days and in the {days} before."
    if previous == 0:
        return GROWING, f"No views in the {days} days before."
    change = round(current / previous - 1, 3)
    if change >= STEADY:
        return GROWING, f"Views up {change:.0%} on the {days} days before."
    if change <= -STEADY:
        return SLOWING, f"Views down {-change:.0%} on the {days} days before."
    return STEADY_WORD, f"Views within {STEADY:.0%} of the {days} days before."


def slowing_since(daily: list) -> date | None:
    """Since when the views dropped, when the last days of `daily` ([ISO day, views], oldest
    first) are clearly below the days before them; else None."""
    earlier, recent = daily[:-RECENT_DAYS], daily[-RECENT_DAYS:]
    if len(earlier) <= RECENT_DAYS:
        return None
    usual = median(views for _, views in earlier)
    if usual < MIN_DAILY_VIEWS or any(views >= usual * DROP for _, views in recent):
        return None
    last = max(index for index, (_, views) in enumerate(daily) if views >= usual)
    return date.fromisoformat(daily[last][0]) + timedelta(days=1)


def rank(word: str, change: float | None) -> tuple[int, bool, float]:
    """Sort key: by word, then the biggest fall (or smallest rise) first."""
    return ORDER.index(word), change is None, change or 0.0
