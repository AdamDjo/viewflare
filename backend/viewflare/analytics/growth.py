"""Growth: where a channel loses people, from thumbnail shown to subscriber, and what to do next.

A count (impressions, views, net subscribers) is compared with what the same channel usually
does in as many days (`verdict.usual`), a rate with its previous period of the same length; never
with another channel or a market average. Shorts and long videos are kept apart in every figure
but net subscribers, which Google partly ties to no format.

The steps are not a subtraction: a view from the Shorts feed needs no click, and impressions
come from another Google report (`video_reach_days`) with its own days than the views
(`channel_analytics_days`). Each rate is computed inside one report only.

A figure Google did not give is None, never 0. Reads the database only.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from viewflare.analytics import channel_analytics, traffic, verdict
from viewflare.content import history
from viewflare.core import features, switch
from viewflare.core.db import Connection, Row

# A fall, or a rise, smaller than this reads as steady.
MOVE = verdict.STEADY
# The usual must hold at least this much for a change of a count to mean something, and both
# periods for a change of a rate.
MIN_IMPRESSIONS = 200
MIN_VIEWS = verdict.MIN_VIEWS
MIN_SUBSCRIBERS = 10
# Clicks both periods need before a change of click rate is more than chance: a count of n
# swings by about 1/sqrt(n) on its own, which is MOVE (15 %) at 45.
MIN_CLICKS = 45
# Below this many impressions there is no click rate to speak of; a video also needs this much
# before it can be given as the example.
MIN_VIDEO_IMPRESSIONS = 100
MIN_VIDEO_VIEWS = 20
ACTIONS = 3

FORMATS = ("long", "shorts")
NOUNS = {"long": "long videos", "shorts": "Shorts"}
ANALYTICS_FORMATS = {"long": "video", "shorts": "short"}


@dataclass
class Window:
    """The two periods one Google report covers for a channel's accounts."""

    first: date
    before: date
    start: date
    end: date

    @property
    def covered(self) -> bool:
        return self.first <= self.before

    @property
    def partial(self) -> bool:
        return self.first > self.start

    @property
    def comparable_from(self) -> date:
        return self.first + (self.start - self.before) * 2 - timedelta(days=1)

    def part(self, day: str) -> int | None:
        """1 for a day of the later period, 0 for the earlier one, None outside both."""
        if self.start.isoformat() <= day <= self.end.isoformat():
            return 1
        return 0 if self.before.isoformat() <= day < self.start.isoformat() else None


@dataclass(frozen=True)
class Video:
    id: int
    title: str
    platform_id: str
    format: str | None
    published: str
    views: int | None
    watched: float | None
    subscribers: int | None
    removed: bool


def _day(day: date) -> str:
    return f"{day:%b} {day.day}"


def _marks(values: list) -> str:
    return ", ".join(["%s"] * len(values))


def _kind(format: str | None, duration: int | None) -> str | None:
    """`long`, `shorts`, or None for a live or a video whose format is unknown."""
    short = history.is_short(format, duration)
    if short is None or format == "live":
        return None
    return "shorts" if short else "long"


def _videos(conn: Connection, accounts: list[int]) -> list[Video]:
    return [
        Video(
            id=row["id"],
            title=row["title"],
            platform_id=row["platform_id"],
            format=_kind(row["format"], row["duration_seconds"]),
            published=row["published_at"][:10],
            views=row["views"],
            watched=row["avg_view_percentage"],
            subscribers=row["subscribers_gained"],
            removed=row["removed_at"] is not None,
        )
        for row in conn.execute(
            "SELECT v.id, v.title, v.platform_id, v.format, v.duration_seconds, v.published_at, "
            "v.views, v.removed_at, s.avg_view_percentage, s.subscribers_gained FROM videos v "
            "LEFT JOIN video_studio_stats s ON s.video_id = v.id "
            f"WHERE v.account_id IN ({_marks(accounts)}) "
            "ORDER BY v.account_id, v.published_at, v.id",
            accounts,
        )
    ]


def _reach_window(conn: Connection, table: str, accounts: list[int], days: int) -> Window | None:
    """Like `channel_analytics.window`, for a reach report. It ends on the last day every
    account has a row for, so a day Google has not reported is never counted as nothing."""
    spans = conn.execute(
        f"SELECT min(day), max(day) FROM {table} "
        f"WHERE account_id IN ({_marks(accounts)}) GROUP BY account_id",
        accounts,
    ).fetchall()
    if not accounts or len(spans) != len(accounts):
        return None
    end = date.fromisoformat(min(span[1] for span in spans))  # reads YYYYMMDD too
    start = end - timedelta(days=days - 1)
    first = date.fromisoformat(max(span[0] for span in spans))
    return Window(first, start - timedelta(days=days), start, end)


def _sum(values: list) -> int | float | None:
    """The total, or None when one of the values is unknown: it is never counted as zero."""
    return None if any(value is None for value in values) else sum(values)


def _weighted(rows: list[Row]) -> float | None:
    """The share watched (percent) over several days, each day weighted by its views."""
    known = [r for r in rows if r["avg_view_percentage"] is not None and r["views"]]
    weight = sum(r["views"] for r in known)
    return sum(r["avg_view_percentage"] * r["views"] for r in known) / weight if weight else None


def _cell(
    reference: float | None,
    value: float | None,
    enough: bool,
    *,
    usual: bool,
    **extra: float | None,
) -> dict:
    """A figure of the period and what it is compared with: the usual, or for a rate the
    period before. `move` is the change the rules act on; `change` is the percentage shown,
    only for a count with a base big enough (`verdict.percent`)."""
    compared = enough and value is not None and reference is not None and reference > 0
    return {
        "value": value,
        "previous": reference if compared else None,
        "change": verdict.percent(reference, value) if compared and usual else None,
        "move": round(value / reference - 1, 3) if compared else None,
        "usual": usual,
        **extra,
    }


def _weeks(conn: Connection, accounts: list[int], window: Window, days: int) -> dict:
    """The usual of each count for `days` days: views and net subscribers from the daily
    figures of the weeks before the period."""
    since = window.start - timedelta(days=verdict.USUAL_WEEKS * 7)
    views: dict[str, dict] = {kind: {} for kind in FORMATS}
    net: dict[str, int | None] = {}
    for row in conn.execute(
        f"SELECT * FROM channel_analytics_days WHERE account_id IN ({_marks(accounts)}) "
        "AND day >= %s AND day < %s",
        [*accounts, since.isoformat(), window.start.isoformat()],
    ):
        day = row["day"]
        for kind in FORMATS:
            if row["format"] == ANALYTICS_FORMATS[kind]:
                views[kind][day] = _sum([views[kind].get(day, 0), row["views"]])
        gained, lost = row["subscribers_gained"], row["subscribers_lost"]
        found = None if gained is None or lost is None else gained - lost
        net[day] = _sum([net.get(day, 0), found])

    def usual(daily: dict) -> float | None:
        found = verdict.usual(daily, window.first, window.start, days)
        return None if found is None else round(found)

    return {
        "views": {kind: usual(views[kind]) for kind in FORMATS},
        "subscribers": usual(net),
    }


def _usual_shown(conn: Connection, accounts: list[int], window: Window, days: int) -> dict:
    """The usual impressions of `days` days, per format."""
    since = window.start - timedelta(days=verdict.USUAL_WEEKS * 7)
    daily: dict[str, dict] = {kind: {} for kind in FORMATS}
    for row in conn.execute(
        "SELECT r.day, r.impressions, v.format, v.duration_seconds FROM video_reach_days r "
        "LEFT JOIN videos v ON v.account_id = r.account_id AND v.platform_id = "
        f"r.video_platform_id WHERE r.account_id IN ({_marks(accounts)}) "
        "AND r.day >= %s AND r.day < %s",
        [*accounts, since.strftime("%Y%m%d"), window.start.strftime("%Y%m%d")],
    ):
        kind = _kind(row["format"], row["duration_seconds"])
        if kind:
            day = date.fromisoformat(row["day"]).isoformat()
            daily[kind][day] = daily[kind].get(day, 0) + row["impressions"]
    found = {kind: verdict.usual(daily[kind], window.first, window.start, days) for kind in FORMATS}
    return {kind: None if value is None else round(value) for kind, value in found.items()}


def _analytics(conn: Connection, accounts: list[int], window: Window) -> list[dict]:
    """The rows of both periods, by period: [earlier, later]."""
    periods: list[list] = [[], []]
    for row in conn.execute(
        f"SELECT * FROM channel_analytics_days WHERE account_id IN ({_marks(accounts)}) "
        "AND day BETWEEN %s AND %s",
        [*accounts, window.before.isoformat(), window.end.isoformat()],
    ):
        periods[window.part(row["day"])].append(row)
    return periods


def _reach(conn: Connection, accounts: list[int], window: Window) -> tuple[dict, dict]:
    """Impressions and clicks: per format as [earlier, later], and per video for the later
    period."""
    totals = {kind: [[0, 0.0], [0, 0.0]] for kind in FORMATS}
    by_video: dict[str, list] = {}
    for row in conn.execute(
        "SELECT r.day, r.video_platform_id, r.impressions, r.clicks, v.format, "
        "v.duration_seconds FROM video_reach_days r LEFT JOIN videos v "
        "ON v.account_id = r.account_id AND v.platform_id = r.video_platform_id "
        f"WHERE r.account_id IN ({_marks(accounts)}) AND r.day BETWEEN %s AND %s",
        [*accounts, window.before.strftime("%Y%m%d"), window.end.strftime("%Y%m%d")],
    ):
        kind = _kind(row["format"], row["duration_seconds"])
        if kind is None:
            continue
        part = int(row["day"] >= window.start.strftime("%Y%m%d"))
        totals[kind][part][0] += row["impressions"]
        totals[kind][part][1] += row["clicks"]
        if part:
            video = by_video.setdefault(row["video_platform_id"], [0, 0.0])
            video[0] += row["impressions"]
            video[1] += row["clicks"]
    return totals, by_video


def _rated_clicks(reach: dict | None, kind: str) -> list[float]:
    return [part[1] for part in reach[kind]] if reach else [0, 0]


def _funnel(
    conn: Connection,
    accounts: list[int],
    views_window: Window | None,
    reach_window: Window | None,
    period: int,
) -> tuple[dict, dict, dict, list[float]]:
    """The steps per format, the net subscribers, the reach per video, and the clicks of long
    videos in both periods."""
    days = _analytics(conn, accounts, views_window) if views_window else None
    reach, by_video = _reach(conn, accounts, reach_window) if reach_window else (None, {})
    steps: dict[str, dict] = {"shown": {}, "clicked": {}, "views": {}, "watched": {}}
    total_views = _sum([r["views"] for r in days[1]]) if days else None
    weeks = _weeks(conn, accounts, views_window, period) if views_window else None
    shown_usual = _usual_shown(conn, accounts, reach_window, period) if reach_window else None
    for kind in FORMATS:
        shown = [None, None]
        rate = [None, None]
        clicks = None
        if reach:
            shown = [part[0] for part in reach[kind]]
            rate = [
                part[1] / part[0] if part[0] >= MIN_VIDEO_IMPRESSIONS else None
                for part in reach[kind]
            ]
            clicks = reach[kind][1][1]
        usual = shown_usual[kind] if shown_usual else None
        steps["shown"][kind] = _cell(usual, shown[1], (usual or 0) >= MIN_IMPRESSIONS, usual=True)
        covered = reach_window is not None and reach_window.covered
        clicked = _cell(
            rate[0],
            rate[1],
            covered
            and min(value or 0 for value in shown) >= MIN_IMPRESSIONS
            and min(_rated_clicks(reach, kind)) >= MIN_CLICKS,
            usual=False,
            clicks=clicks,
        )
        if kind == "shorts":
            # A Short is met in the feed, where nothing is clicked: its rate is shown, never
            # judged. Its "was" stays, without a change.
            clicked |= {"previous": rate[0] if covered else None, "change": None, "move": None}
        steps["clicked"][kind] = clicked
        rows = [
            [r for r in part if r["format"] == ANALYTICS_FORMATS[kind]] for part in days or ([], [])
        ]
        views = [_sum([r["views"] for r in part]) if days else None for part in rows]
        share = views[1] / total_views if total_views and views[1] is not None else None
        usual = weeks["views"][kind] if weeks else None
        steps["views"][kind] = _cell(
            usual, views[1], (usual or 0) >= MIN_VIEWS, usual=True, share=share
        )
        watched = [_weighted(part) for part in rows]
        steps["watched"][kind] = _cell(
            watched[0],
            watched[1],
            views_window is not None
            and views_window.covered
            and min(value or 0 for value in views) >= MIN_VIEWS,
            usual=False,
        )
    net = [None, None]
    if days:
        for index, part in enumerate(days):
            gained = _sum([r["subscribers_gained"] for r in part])
            lost = _sum([r["subscribers_lost"] for r in part])
            net[index] = None if gained is None or lost is None else gained - lost
    usual = weeks["subscribers"] if weeks else None
    subscribers = _cell(usual, net[1], (usual or 0) >= MIN_SUBSCRIBERS, usual=True)
    return steps, subscribers, by_video, _rated_clicks(reach, "long")


STEP_NAMES = {
    "shown": "impressions",
    "clicked": "click rate",
    "views": "views",
    "watched": "share watched",
    "subscribers": "net subscribers",
}


def _moves(steps: dict, subscribers: dict) -> list[tuple[float, str, str | None, dict]]:
    """(change, step, format, cell) of every step that can be compared, the worst first."""
    cells = [
        (step, kind, cell) for step, by_kind in steps.items() for kind, cell in by_kind.items()
    ]
    cells.append(("subscribers", None, subscribers))
    return sorted(
        (
            (cell["move"], step, kind, cell)
            for step, kind, cell in cells
            if cell["move"] is not None
        ),
        key=lambda move: move[0],
    )


def _name(step: str, kind: str | None) -> str:
    return STEP_NAMES[step] + (f" of {NOUNS[kind]}" if kind else "")


@dataclass
class Move:
    """A step that rose or fell, and what may be concluded from it."""

    change: float
    step: str
    format: str | None
    cell: dict
    # The one video a fall of the click rate comes from, with the rate of all the others.
    video: Video | None = None
    rest: float | None = None
    # The click rate fell only because many more thumbnails were shown, and clicks held.
    spread: bool = False

    @property
    def weak(self) -> bool:
        """Whether this fall is the channel's, and may be called its weak step."""
        return self.change <= -MOVE and self.video is None and not self.spread


def _one_video(
    cell: dict, videos: list[Video], by_video: dict
) -> tuple[Video, float | None] | tuple[None, None]:
    """The video a fall of the click rate comes from: without it, the rate of the others has
    not fallen by MOVE, or there are too few impressions left to speak of one."""
    long = [v for v in videos if v.format == "long" and v.platform_id in by_video]
    if not long:
        return None, None
    shown = sum(by_video[v.platform_id][0] for v in long)
    clicks = sum(by_video[v.platform_id][1] for v in long)

    def without(video: Video) -> tuple[int, float]:
        rest = shown - by_video[video.platform_id][0]
        return rest, (clicks - by_video[video.platform_id][1]) / rest if rest else 0.0

    best = max(long, key=lambda v: without(v)[1])
    rest, rate = without(best)
    if by_video[best.platform_id][1] / by_video[best.platform_id][0] >= clicks / shown:
        return None, None
    if rest < MIN_VIDEO_IMPRESSIONS:
        few = by_video[best.platform_id][0] > rest
        return (best, None) if few else (None, None)
    return (best, rate) if rate > cell["previous"] * (1 - MOVE) else (None, None)


def _conclusions(
    steps: dict, subscribers: dict, videos: list[Video], by_video: dict, clicks: list[float]
) -> list[Move]:
    """Every step that can be compared, the worst first."""
    found = []
    for change, step, kind, cell in _moves(steps, subscribers):
        move = Move(change, step, kind, cell)
        if step == "clicked" and change <= -MOVE:
            move.video, move.rest = _one_video(cell, videos, by_video)
            reach = steps["shown"][kind]["move"]
            move.spread = reach is not None and reach >= MOVE and clicks[1] >= clicks[0]
        found.append(move)
    return found


def _against(step: str, cell: dict, days: int) -> str:
    """The figure beside what it is compared with."""
    value, previous = _figure(step, cell["value"]), _figure(step, cell["previous"])
    if cell["usual"]:
        return f"{value}, usually {previous}"
    return f"{value} against {previous} in the {days} days before"


def _moved(move: Move, days: int) -> str:
    """How far a step moved: a percentage where one is honest, else the two figures."""
    change = move.cell["change"]
    if change is None:
        return _against(move.step, move.cell, days)
    way = "up" if change > 0 else "down"
    return f"{way} {abs(change):.0%} on its usual {verdict.unit(days)}"


def _summary(moves: list[Move], days: int) -> str:
    if not moves:
        return "Not enough to compare yet, so no step is called weak."
    weak = next((move for move in moves if move.weak), None)
    if weak:
        return f"Weakest step: {_name(weak.step, weak.format)}, {_moved(weak, days)}."
    one = next((move for move in moves if move.video), None)
    if one:
        return (
            f"The lower {_name(one.step, one.format)} comes from one video, "
            f"“{one.video.title}”, not from the channel."
        )
    if any(move.spread for move in moves):
        return (
            "No step is called weak: the click rate fell while more thumbnails were shown "
            "and clicks held."
        )
    return f"No step that can be compared fell by {MOVE:.0%} or more."


def _figure(step: str, value: float) -> str:
    if step == "clicked":
        return f"{value:.1%}"
    if step == "watched":
        return f"{value:.0f}%"
    return f"{value:+,}" if step == "subscribers" else f"{value:,}"


def _advice(video: Video, finding: str, number: str, step: str, works: bool) -> dict:
    return {
        "finding": finding,
        "number": number,
        "step": step,
        "videoId": video.id,
        "videoTitle": video.title,
        "works": works,
    }


def _between(video: Video, start: date, end: date) -> bool:
    return start.isoformat() <= video.published <= end.isoformat()


def _action(
    change: float,
    step: str,
    kind: str | None,
    cell: dict,
    days: int,
    videos: list[Video],
    by_video: dict,
    window: Window,
) -> dict | None:
    """What to do about one step that moved, with the video that shows it. None when nothing
    honest follows. `window` is the one of the report the step comes from."""
    fell = change < 0
    listed = [v for v in videos if not v.removed and (kind is None or v.format == kind)]
    recent = [v for v in listed if _between(v, window.start, window.end)]
    against = _against(step, cell, days)
    if step in ("shown", "views"):
        earlier = [
            v for v in listed if _between(v, window.before, window.start - timedelta(days=1))
        ]
        known = [v for v in earlier if v.views is not None]
        # Fewer uploads is the only cause the figures can show. Without it, nothing follows.
        if not fell or len(recent) >= len(earlier) or not known:
            return None
        what = "thumbnail impressions" if step == "shown" else "views"
        return _advice(
            max(known, key=lambda v: v.views),
            f"Fewer new {NOUNS[kind]}, and fewer {what}.",
            f"{len(recent)} new against {len(earlier)} the {days} days before; {what} {against}.",
            "Publish as often as before. A follow-up to your most viewed one of that time is "
            "a place to start.",
            False,
        )
    pick = min if fell else max
    if step == "clicked":
        rated = {
            v: by_video[v.platform_id][1] / by_video[v.platform_id][0]
            for v in listed
            if by_video.get(v.platform_id, [0])[0] >= MIN_VIDEO_IMPRESSIONS
        }
        if not rated:
            return None
        video = pick(rated, key=rated.get)
        return _advice(
            video,
            f"{'Fewer' if fell else 'More'} people click the thumbnails of your {NOUNS[kind]}.",
            f"{against}. This one: {rated[video]:.1%} on "
            f"{by_video[video.platform_id][0]:,} impressions.",
            "Give this one a new thumbnail or title first."
            if fell
            else "Reuse what its thumbnail and title do on the next one.",
            not fell,
        )
    if step == "watched":
        known = [v for v in recent if v.watched is not None and (v.views or 0) >= MIN_VIDEO_VIEWS]
        if not known:
            return None
        video = pick(known, key=lambda v: v.watched)
        return _advice(
            video,
            f"People watch {'less' if fell else 'more'} of your {NOUNS[kind]}.",
            f"{against}. This one: {video.watched:.0f}%.",
            "Find where viewers leave it, and tighten that part in the next one."
            if fell
            else "Open its retention curve to see where viewers stay.",
            not fell,
        )
    known = [v for v in recent if v.subscribers]
    if not known:
        return None
    video = max(known, key=lambda v: v.subscribers)
    return _advice(
        video,
        f"{'Fewer' if fell else 'More'} net subscribers than usual.",
        f"{against}. This one brought the most of your new videos: {video.subscribers:,}.",
        "Make another one on the same subject." if fell else None,
        not fell,
    )


def _explained(move: Move, by_video: dict, days: int) -> dict:
    """The advice about the one video a fall of the click rate comes from."""
    shown, clicks = by_video[move.video.platform_id]
    number = (
        f"{_against('clicked', move.cell, days)}. "
        f"This one: {clicks / shown:.1%} on {shown:,} impressions"
    )
    number += f"; the others: {move.rest:.1%}." if move.rest is not None else "."
    return _advice(
        move.video,
        f"One video pulls down the click rate of your {NOUNS[move.format]}.",
        number,
        "Give this one a new thumbnail or title first.",
        False,
    )


def _actions(
    moves: list[Move],
    days: int,
    videos: list[Video],
    by_video: dict,
    views_window: Window | None,
    reach_window: Window | None,
) -> list[tuple[Move, dict]]:
    """At most ACTIONS next steps: the falls first, the worst first, then what rose."""
    falls = [move for move in moves if move.weak or move.video]
    rises = [move for move in reversed(moves) if move.change >= MOVE]
    found: list[tuple[Move, dict]] = []
    for move in falls + rises:
        if move.video:
            action = _explained(move, by_video, days)
        else:
            window = reach_window if move.step in ("shown", "clicked") else views_window
            action = _action(
                move.change, move.step, move.format, move.cell, days, videos, by_video, window
            )
        # One next step per video: two about the same one would read as the same advice.
        if action and all(action["videoId"] != other["videoId"] for _, other in found):
            found.append((move, action))
    return found[:ACTIONS]


def _notes(views: Window | None, reach: Window | None, days: int) -> list[str]:
    """What the figures cover, and what they cannot say yet, in one short line."""
    parts = []
    for window, what in ((reach, "Impressions"), (views, "Views")):
        parts.append(f"{what} to {_day(window.end)}" if window else f"{what} not sent yet")
    window = views or reach
    if window:
        if window.partial:
            parts.append(f"history from {_day(window.first)}")
        ready = verdict.comparable_from(window.first, days)
        if ready > window.end:
            parts.append(f"compared from {_day(ready)}, {ready.year}")
    return [" · ".join(parts)]


def _sources(
    conn: Connection,
    channel_id: int,
    accounts: list[int],
    videos: list[Video],
    days: int,
    enabled: dict[str, bool],
) -> dict:
    """Views by traffic source (each video's whole life) and click rate by source (the last
    `days` days), long videos and Shorts apart."""
    if not enabled[traffic.FEATURE]:
        return {"enabled": False}
    kinds = {v.platform_id: v.format for v in videos if not v.removed}
    rows: dict[str, list] = {kind: [] for kind in FORMATS}
    for row in conn.execute(
        "SELECT video_platform_id, source, views FROM traffic_views "
        f"WHERE account_id IN ({_marks(accounts)}) AND video_platform_id != %s "
        "ORDER BY account_id, video_platform_id, source",
        [*accounts, traffic.CHANNEL],
    ):
        kind = kinds.get(row["video_platform_id"])
        if kind:
            rows[kind].append((row["source"], row["views"]))
    reach = note = through = None
    if enabled[channel_analytics.FEATURE]:
        window = _reach_window(conn, "video_reach_source_days", accounts, days)
        if window:
            through = window.end.isoformat()
            reach = traffic.reach_by_source(
                conn, channel_id=channel_id, start=window.start.isoformat(), end=through
            )
        else:
            failed = conn.execute(
                f"SELECT error FROM reach_source_jobs WHERE account_id IN ({_marks(accounts)}) "
                "AND error IS NOT NULL ORDER BY account_id",
                accounts,
            ).fetchone()
            note = (
                f"Click rate by source could not be fetched: {failed['error']}"
                if failed
                else "Google has not delivered click rate by source yet. The first figures "
                "come 1 to 2 days after Google is connected."
            )
    else:
        note = "Click rate by source needs Studio metrics, off for this channel."
    return {
        "enabled": True,
        **{kind: traffic.group(found) for kind, found in rows.items()},
        "reach": reach,
        "reach_through": through,
        "reach_note": note,
    }


def _channel(
    conn: Connection,
    channel: Row,
    accounts: list[Row],
    enabled: dict[str, bool],
    days: int,
) -> tuple[dict, list[Move], list[tuple[Move, dict]], dict]:
    """The card of one channel, with its moves and next steps for the Overview."""
    ids = [account["id"] for account in accounts]
    connected = bool(accounts) and all(account["connected"] for account in accounts)
    card = {
        "id": channel["id"],
        "name": channel["name"],
        "avatar_url": channel["avatar_url"],
        "state": "ready",
        "off": False,
        "reconnect": any(account["needs_reconnect"] for account in accounts),
        "funnel": None,
        "actions": [],
        "sources": None,
    }
    if not accounts:
        return card | {"state": "no_youtube"}, [], [], {}
    videos = _videos(conn, ids)
    studio_on = enabled[channel_analytics.FEATURE]
    if studio_on and not connected:
        return card | {"state": "connect"}, [], [], {}
    card["sources"] = _sources(conn, channel["id"], ids, videos, days, enabled)
    if not studio_on:
        return card | {"state": "off"}, [], [], {}
    found = channel_analytics.window(conn, ids, days)
    views_window = Window(*found) if found else None
    reach_window = _reach_window(conn, "video_reach_days", ids, days)
    if not (views_window or reach_window):
        return card | {"state": "waiting"}, [], [], {}
    steps, subscribers, by_video, clicks = _funnel(conn, ids, views_window, reach_window, days)
    moves = _conclusions(steps, subscribers, videos, by_video, clicks)
    weak = next((move for move in moves if move.weak), None)
    card["funnel"] = {
        # A format without a single view or impression in these days has no column.
        "formats": [
            kind
            for kind in FORMATS
            if any(steps[step][kind]["value"] for step in ("shown", "views"))
        ],
        "steps": steps,
        "subscribers": subscribers,
        "weakest": {"step": weak.step, "format": weak.format} if weak else None,
        "summary": _summary(moves, days),
        "notes": _notes(views_window, reach_window, days),
    }
    actions = _actions(moves, days, videos, by_video, views_window, reach_window)
    card["actions"] = [action for _, action in actions]
    return card, moves, actions, by_video


def _channels(conn: Connection, days: int, channel_id: int | None) -> list[tuple]:
    where = "AND id = %s " if channel_id is not None else ""
    channels = conn.execute(
        "SELECT id, name, avatar_url FROM channels WHERE user_id = viewflare_user_id() "
        f"AND archived_at IS NULL {where}"
        "ORDER BY created_at, id",
        () if channel_id is None else (channel_id,),
    ).fetchall()
    states = features.enabled_for_many(conn, [channel["id"] for channel in channels])
    accounts = conn.execute(
        "SELECT a.id, a.channel_id, coalesce(g.needs_reconnect, false) AS needs_reconnect, "
        "g.account_id IS NOT NULL AS connected FROM accounts a "
        "LEFT JOIN google_connections g ON g.account_id = a.id "
        "WHERE a.user_id = viewflare_user_id() AND a.platform = 'youtube' "
        "AND a.platform_id IS NOT NULL "
        "AND a.archived_at IS NULL ORDER BY a.id"
    ).fetchall()
    return [
        _channel(
            conn,
            channel,
            [a for a in accounts if a["channel_id"] == channel["id"]],
            states[channel["id"]],
            days,
        )
        for channel in channels
    ]


def _without_comparison(note: str) -> str:
    """A note on the figures, without the day a comparison starts."""
    return " · ".join(p for p in note.split(" · ") if not p.startswith("compared from"))


def _figures_only(card: dict) -> dict:
    """The card of a channel that is off: its figures, and nothing concluded from them."""
    funnel = card["funnel"]
    if funnel:
        cells = [cell for by_kind in funnel["steps"].values() for cell in by_kind.values()]
        for cell in [*cells, funnel["subscribers"]]:
            cell |= {"change": None, "move": None}
        notes = [_without_comparison(note) for note in funnel["notes"]]
        funnel |= {"weakest": None, "summary": None, "notes": notes}
    return card | {"off": True, "actions": []}


def build(conn: Connection, days: int, channel_id: int | None = None) -> list[dict]:
    """The growth figures of one channel, or of every one that is on, in the order they were
    made. A channel that is off, asked for by itself, has its figures without conclusions."""
    off = switch.off_channels(conn)
    cards = [card for card, *_ in _channels(conn, days, channel_id)]
    if channel_id is None:
        return [card for card in cards if card["id"] not in off]
    return [_figures_only(card) if card["id"] in off else card for card in cards]


def _figures(move: Move, by_video: dict, days: int) -> str:
    """The figures of a conclusion, in as few words as can be read."""
    if move.video:
        shown, clicks = by_video[move.video.platform_id]
        rest = f" · others {move.rest:.1%}" if move.rest is not None else ""
        return f"{clicks / shown:.1%} on {shown:,} impressions{rest}"
    value = _figure(move.step, move.cell["value"])
    previous = _figure(move.step, move.cell["previous"])
    before = "usually" if move.cell["usual"] else f"{days} days before:"
    return f"{value} · {before} {previous}"


def _highlight(
    card: dict, move: Move, action: dict | None, video: int | None, figures: str
) -> dict:
    """One conclusion for the top of Overview. `video` is the one it may name."""
    way = "up" if move.change > 0 else "down"
    name = _name(move.step, move.format)
    title = f"{name[0].upper()}{name[1:]} {way}"
    if move.video:
        title = f"One video pulls down the {name}"
    elif move.cell["change"] is not None:
        title += f" {abs(move.cell['change']):.0%}"
    named = action if action and action["videoId"] == video else None
    return {
        "channel_id": card["id"],
        "channel": card["name"],
        "format": move.format,
        "title": title,
        "figures": figures,
        "step": named["step"] if named else None,
        "video_id": named["videoId"] if named else None,
        "video_title": named["videoTitle"] if named else None,
    }


def highlights(
    conn: Connection,
    days: int,
    *,
    moment: int | None,
    fading: dict[int, str],
    silent: set[int],
) -> dict:
    """The clearest rise and the clearest problem among all channels, each against its own
    past. A problem with a video to act on comes first, and a channel without a new video is
    not told so twice. `moment` is the video already shown beside them, never named again;
    `fading` says what a channel's rise of views or impressions comes with."""
    off = switch.off_channels(conn)
    channels = [found for found in _channels(conn, days, None) if found[0]["id"] not in off]

    def act_on(move: Move, actions: list) -> tuple[dict | None, int | None]:
        """The advice of a fall, and the video it may name: none for a matter of volume."""
        action = next((a for m, a in actions if m is move), None)
        if not action or move.step in ("shown", "views"):
            return action, None
        # The video of the moment is not named twice, unless it is itself the problem.
        if action["videoId"] == moment and not move.video:
            return action, None
        return action, action["videoId"]

    falls = [
        (move, card, by_video, *act_on(move, actions))
        for card, moves, actions, by_video in channels
        for move in moves
        if (move.weak or move.video)
        # Fewer views without a new video: the channel's own card says why.
        and (card["id"] not in silent or act_on(move, actions)[1])
    ]
    fix = None
    if falls:
        move, card, by_video, action, video = min(
            falls, key=lambda found: (found[4] is None, found[0].change)
        )
        fix = _highlight(card, move, action, video, _figures(move, by_video, days))
        if action and not video and move.step in ("shown", "views"):
            fix["step"] = "Publish as often as before."

    def comes_with(move: Move, card: dict) -> str | None:
        return fading.get(card["id"]) if move.step in ("shown", "views") else None

    rises = [
        (move, card, actions, by_video)
        for card, moves, actions, by_video in channels
        for move in moves
        if move.change >= MOVE
        # Never the opposite of the problem beside it.
        and not (fix and (fix["channel_id"], fix["format"]) == (card["id"], move.format))
    ]
    works = None
    if rises:
        # A rise that lasts before one that is ending or is one video's; then the biggest.
        move, card, actions, by_video = max(
            rises, key=lambda f: (comes_with(f[0], f[1]) is None, f[0].change)
        )
        action = next((a for m, a in actions if m is move), None)
        video = action["videoId"] if action and action["videoId"] != moment else None
        figures = _figures(move, by_video, days)
        if said := comes_with(move, card):
            figures += f" · {said}"
        works = _highlight(card, move, action, video, figures)
    return {
        "compared": any(moves for _, moves, _, _ in channels),
        "works": works,
        "fix": fix,
    }
