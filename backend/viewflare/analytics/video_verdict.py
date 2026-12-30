"""How a video is doing, in one or two words with the reason.

A video is only ever compared with the other videos of its own channel and format: Shorts
with Shorts, long videos with long videos.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from statistics import median

from viewflare.content import history
from viewflare.core import switch
from viewflare.core.db import Connection

RISING = "Rising"
FEW_CLICKS = "Few clicks"
LOW_WATCH = "Low watch"
SLOW = "Slow"
STRONG = "Strong"
NORMAL = "Normal"
TOO_EARLY = "Too early"
# The words that ask for a look at the video.
LOOK = (FEW_CLICKS, LOW_WATCH, SLOW)

# A video needs this many others of its format before there is a "usual" to compare with:
# the same as its score, so the words Strong and Slow never rest on three videos.
MIN_PEERS = history.SCORE_MIN_PEERS
# Younger than this, a handful of views decides everything.
MIN_AGE = 6 * history.HOUR
# Past this age a video has had most of its views: its total compares with other settled ones.
SETTLED_AGE = 7 * history.DAY
# Views against the usual: under the first is slow, from the second on is strong.
# Click-through rate and average share watched, against the usual.
FEW_CLICKS_SHARE = 0.7
LOW_WATCH_SHARE = 0.75
# Below these, a rate or an average says nothing.
MIN_IMPRESSIONS = 100
MIN_VIEWS = 50


@dataclass(frozen=True)
class Video:
    id: int
    channel_id: int
    short: bool | None
    age: int
    views: int | None
    rising: bool
    # Views against the median of similar videos at the same age (`history.update_metrics`).
    score: float | None
    ctr: float | None
    impressions: int | None
    watched: float | None
    # The quarters of the usual, on the scale of `score`.
    score_low: float | None = None
    score_high: float | None = None


@dataclass(frozen=True)
class Verdict:
    word: str
    reason: str
    # The video's figure against the channel's usual, when there is one to show.
    number: str | None = None
    # What to do next; None when nothing honest follows from the finding.
    step: str | None = None

    @property
    def needs_look(self) -> bool:
        return self.word in LOOK


def _against(
    video: Video, peers: list[Video], value: Callable[[Video], float | None]
) -> tuple[float, float] | None:
    """The video's figure and the median of its peers', None without enough of them."""
    own = value(video)
    others = [v for peer in peers if peer.id != video.id and (v := value(peer)) is not None]
    if own is None or len(others) < MIN_PEERS:
        return None
    usual = median(others)
    return (own, usual) if usual > 0 else None


def _rate(video: Video) -> float | None:
    return video.ctr if (video.impressions or 0) >= MIN_IMPRESSIONS else None


def _watched(video: Video) -> float | None:
    return video.watched if (video.views or 0) >= MIN_VIEWS else None


def _settled_views(video: Video) -> float | None:
    return video.views if video.age >= SETTLED_AGE else None


def _settled(video: Video, peers: list[Video]) -> tuple[float, float, float] | None:
    """The video's total views over the median of its latest settled peers, with their
    quarters on the same scale."""
    own = _settled_views(video)
    latest = sorted((p for p in peers if p.id != video.id), key=lambda p: p.age)
    others = [v for p in latest if (v := _settled_views(p)) is not None][: history.SCORE_PEERS]
    if own is None or len(others) < MIN_PEERS:
        return None
    low, usual, high = history.usual_range(others)
    return (own / usual, low / usual, high / usual) if usual > 0 else None


def of(video: Video, peers: list[Video]) -> Verdict:
    """The verdict of `video`; `peers` are the videos of its channel and format."""
    if video.rising:
        return Verdict(RISING, "The last 24 hours brought at least twice its usual daily views.")
    if video.short is None:
        return Verdict(TOO_EARLY, "Not known yet whether it is a Short.")
    if video.age < MIN_AGE:
        return Verdict(TOO_EARLY, "Released a few hours ago.")
    kind = "Shorts" if video.short else "videos"

    # A Short is mostly met in the feed, where there is no thumbnail to click.
    rate = None if video.short else _against(video, peers, _rate)
    if rate is not None and rate[0] / rate[1] < FEW_CLICKS_SHARE:
        return Verdict(
            FEW_CLICKS,
            "Its thumbnail is clicked much less than on this channel's other videos.",
            f"{rate[0]:.1%} CTR, usually {rate[1]:.1%}",
            "Try a new title or thumbnail.",
        )
    watched = _against(video, peers, _watched)
    if watched is not None and watched[0] / watched[1] < LOW_WATCH_SHARE:
        return Verdict(
            LOW_WATCH,
            f"Viewers watch much less of it than of this channel's other {kind}.",
            f"{watched[0]:.0f}% watched, usually {watched[1]:.0f}%",
            "Find where viewers leave, and tighten that part next time.",
        )

    if video.score is not None:
        found = video.score, video.score_low, video.score_high
        others = f"this channel's {kind} had at the same age"
    else:
        found = _settled(video, peers)
        others = f"this channel's other {kind} older than a week"
    if found is None:
        return Verdict(TOO_EARLY, f"Not enough {kind} of this channel to compare with yet.")
    views, low, high = found
    side = history.stands_out(views, low, high)
    number = f"{views:.1f}\u00d7 its usual views"
    if side < 0:
        return Verdict(SLOW, f"Far fewer views than {others}.", number)
    if side > 0:
        # No next step: one strong video does not say what to repeat.
        return Verdict(STRONG, f"Far more views than {others}.", number)
    return Verdict(NORMAL, f"About as many views as {others}.", number)


def judge(conn: Connection, account_ids: list[int], now: int, fresh: str) -> dict[int, Verdict]:
    """The verdict of every listed video of these accounts, by video ID. `fresh` is the SQL
    condition for stats recent enough to speak of the last 24 hours. The videos of a channel
    that is off have none."""
    off = switch.off_channels(conn)
    marks = ",".join(["%s"] * len(account_ids)) or "NULL"
    groups: dict[tuple[int, bool | None], list[Video]] = defaultdict(list)
    for row in conn.execute(
        "SELECT videos.id, accounts.channel_id, videos.format, videos.duration_seconds, "
        f"videos.published_at, videos.views, ({fresh}) AND videos.rising AS rising, "
        "videos.score, videos.score_low, videos.score_high, s.ctr, s.impressions, "
        "s.avg_view_percentage FROM videos "
        "JOIN accounts ON accounts.id = videos.account_id "
        "LEFT JOIN video_studio_stats s ON s.video_id = videos.id "
        f"WHERE videos.account_id IN ({marks}) AND videos.removed_at IS NULL",
        account_ids,
    ):
        if row["channel_id"] in off:
            continue
        short = history.is_short(row["format"], row["duration_seconds"])
        groups[row["channel_id"], short].append(
            Video(
                id=row["id"],
                channel_id=row["channel_id"],
                short=short,
                age=now - history.epoch(row["published_at"]),
                views=row["views"],
                rising=bool(row["rising"]),
                score=row["score"],
                score_low=row["score_low"],
                score_high=row["score_high"],
                ctr=row["ctr"],
                impressions=row["impressions"],
                watched=row["avg_view_percentage"],
            )
        )
    return {video.id: of(video, peers) for peers in groups.values() for video in peers}
