"""How a channel is doing, in one or two words with the reason.

A channel is only ever compared with its own past: a Shorts channel and a long-video channel
have nothing to say to each other.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, timedelta
from statistics import median

# A change within this share of the usual reads as steady.
STEADY = 0.15
# Below this many views now and in a usual period, there is nothing to say.
MIN_VIEWS = 50
# A channel needs this many videos before it has a "normal" to compare with.
MIN_VIDEOS = 3

# What a channel usually does: the median of its earlier full weeks, so that one hit or one
# empty week does not move it. Fewer weeks than MIN_WEEKS is no usual at all.
USUAL_WEEKS = 12
MIN_WEEKS = 4
# A percentage needs a base of this many, and stops at a doubling: beyond either, only the
# two figures are shown.
PERCENT_BASE = 500
MAX_RISE = 1.0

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
ONE_VIDEO = "Mostly one video"
SLOWING = "Slowing"
STEADY_WORD = "Steady"
GROWING = "Growing"

# The order of the channel list: what needs attention first.
ORDER = (
    SLOWING,
    SLOWING_LATELY,
    NO_NEW_VIDEO,
    QUIET,
    ONE_VIDEO,
    STEADY_WORD,
    GROWING,
    TOO_EARLY,
    NO_YOUTUBE,
)


def usual(daily: Mapping[str, float | None], first: date, start: date, days: int) -> float | None:
    """What `days` days usually bring, from the full weeks of `daily` ({ISO day: figure}) just
    before `start`, down to `first`, where the history begins. A day without an entry had no
    activity; a week with an unknown figure (None) is left out. None under MIN_WEEKS weeks."""
    weeks: list[float] = []
    begin = start - timedelta(days=7)
    for _ in range(USUAL_WEEKS):
        if begin < first:
            break
        week = [daily.get((begin + timedelta(days=step)).isoformat(), 0) for step in range(7)]
        if all(value is not None for value in week):
            weeks.append(sum(week))
        begin -= timedelta(days=7)
    return median(weeks) * days / 7 if len(weeks) >= MIN_WEEKS else None


def comparable_from(first: date, days: int) -> date:
    """The first day a period of `days` days can end with MIN_WEEKS full weeks before it."""
    return first + timedelta(days=MIN_WEEKS * 7 + days - 1)


def percent(reference: float | None, value: float | None) -> float | None:
    """The change to show as a percentage, or None when the two figures say it better."""
    if reference is None or value is None or reference < PERCENT_BASE:
        return None
    change = value / reference - 1
    return None if change > MAX_RISE else round(change, 3)


def unit(days: int) -> str:
    return "week" if days == 7 else f"{days} days"


def word_for(current: float, reference: float) -> str:
    """Growing, Steady, Slowing or Quiet, from the views of a period against its usual."""
    if current < MIN_VIEWS and reference < MIN_VIEWS:
        return QUIET
    if current >= reference * (1 + STEADY) and current > reference:
        return GROWING
    return SLOWING if current <= reference * (1 - STEADY) else STEADY_WORD


def of(
    *,
    videos: int,
    current: int | None,
    usual: float | None,
    days: int,
    ready: date | None = None,
) -> tuple[str, str]:
    """The word and its reason, from the views of the last `days` against what `days` days
    usually bring. `ready` is the day there will be a usual, when that is still to come."""
    if videos < MIN_VIDEOS:
        return TOO_EARLY, f"{videos} of the {MIN_VIDEOS} videos needed to compare."
    if current is None or usual is None:
        when = f" Compared from {ready:%b} {ready.day}." if ready else ""
        return TOO_EARLY, f"Not enough history to know a usual {unit(days)}.{when}"
    word = word_for(current, usual)
    if word == QUIET:
        return word, f"Under {MIN_VIEWS} views, as usual."
    if word == STEADY_WORD:
        return word, f"Close to its usual {unit(days)}."
    change = percent(usual, current)
    if change is not None:
        way = "Up" if change > 0 else "Down"
        return word, f"{way} {abs(change):.0%} on its usual {unit(days)}."
    per = "a week" if days == 7 else f"in {days} days"
    return word, f"{current:,} views, usually {usual:,.0f} {per}."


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
