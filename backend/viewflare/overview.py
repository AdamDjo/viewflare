"""The Overview page: what to act on today, and how each channel is doing.

Everything is computed from the stored videos and their history: reading it never calls
a platform. A figure the history cannot support yet is None, never a guess.
"""

from __future__ import annotations

import sqlite3
from bisect import bisect_left
from dataclasses import dataclass, field
from statistics import median

from viewflare import comments, emails, features, history, launches, publishing_time
from viewflare.history import DAY, HOUR
from viewflare.launch_history import estimates as launch_estimates

WEEK = 7 * DAY
MONTH = 30 * DAY

# A window is only complete when snapshots are close to both its ends. Old history keeps one
# snapshot a day, so two of them can be almost two days apart.
BOUNDARY_GAP = 2 * DAY
END_GAP = DAY

TODAY_LIMIT = 5
LAUNCH_AGE = 2 * DAY
SINKING_MAX_AGE = 7 * DAY
# Younger than this, a handful of views swings the score too much to call a video slow.
SINKING_MIN_AGE = 6 * HOUR
SINKING_SCORE = 0.6

# A channel needs this many videos before it has a "normal" to compare with.
MIN_VIDEOS = 3
# Month over month, a change within this share reads as steady.
STEADY = 0.15
GOAL_SUBSCRIBERS = 1000

# Advice compares settled videos only: a video released yesterday has not had its views yet.
ADVICE_MIN_AGE = WEEK
ADVICE_MIN_GROUP = 3
ADVICE_FORMAT_RATIO = 1.5
ADVICE_BUCKET_RATIO = 1.3
# Label, whether it holds Shorts, and the lengths it covers.
BUCKETS = (
    ("Shorts", True, 0, 10**9),
    ("Videos up to 8 minutes", False, 0, 8 * 60),
    ("Videos of 8 to 15 minutes", False, 8 * 60 + 1, 15 * 60),
    ("Videos over 15 minutes", False, 15 * 60 + 1, 10**9),
)


@dataclass
class Video:
    id: int
    channel_id: int
    account_id: int
    platform_id: str
    title: str
    thumbnail_url: str | None
    published: int
    duration: int | None
    views: int | None
    views_24h: int | None
    rising: bool
    score: float | None
    synced: int
    # [(Unix seconds, views)], oldest first.
    points: list[tuple[int, int]] = field(default_factory=list)
    # What YouTube says it is (`short`, `video`, `live`), None until it says.
    format: str | None = None

    @property
    def url(self) -> str:
        return f"https://www.youtube.com/watch?v={self.platform_id}"

    @property
    def is_short(self) -> bool:
        return bool(history.is_short(self.format, self.duration))

    def in_bucket(self, short: bool, low: int, high: int) -> bool:
        return self.duration is not None and self.is_short == short and low <= self.duration <= high


def _value_at(points: list[tuple[int, int]], moment: int) -> float:
    """Views at `moment`, read between the two snapshots around it. `moment` must not be
    older than the first snapshot."""
    after = bisect_left(points, (moment,))
    if after == len(points):
        return points[-1][1]
    t1, v1 = points[after]
    if t1 == moment or after == 0:
        return v1
    t0, v0 = points[after - 1]
    return v0 + (v1 - v0) * (moment - t0) / (t1 - t0)


def _near(points: list[tuple[int, int]], moment: int) -> bool:
    """Whether the history says enough about `moment`, which is not older than its start."""
    after = bisect_left(points, (moment,))
    if after == len(points):
        return moment - points[-1][0] <= END_GAP
    return points[after][0] == moment or points[after][0] - points[after - 1][0] <= BOUNDARY_GAP


def gain(video: Video, start: int, end: int) -> tuple[int | None, bool]:
    """Views a video gained between `start` and `end`, and whether the history covers it all.

    With a history starting inside the window, or with holes at either end of it, the gain
    that is known is returned as incomplete. None when nothing at all is known.
    """
    if video.published >= end:
        return 0, True
    points = video.points
    # Tracked from its first day: it had no views when it was released.
    if points and 0 < points[0][0] - video.published <= DAY:
        points = [(video.published, 0), *points]
    if not points or points[0][0] > end:
        return None, False
    last = _value_at(points, end)
    complete = _near(points, end)
    if video.published >= start:
        return round(last), complete
    if points[0][0] <= start:
        return max(0, round(last - _value_at(points, start))), complete and _near(points, start)
    return max(0, round(last - points[0][1])), False


def total_gain(videos: list[Video], start: int, end: int) -> tuple[int | None, bool]:
    """The gain of several videos, and whether every one of them is fully covered. Videos
    whose view count the platform never gave are left out."""
    counted = [video for video in videos if video.points or video.views is not None]
    found = [gain(video, start, end) for video in counted]
    known = [value for value, _ in found if value is not None]
    if counted and not known:
        return None, False
    return sum(known), all(complete for _, complete in found)


def _change(current: tuple[int | None, bool], previous: tuple[int | None, bool]) -> float | None:
    """Relative change between two windows, only when both are fully known."""
    if not (current[1] and previous[1]) or not previous[0] or current[0] is None:
        return None
    return round(current[0] / previous[0] - 1, 3)


def _load_videos(
    conn: sqlite3.Connection, now: int, history_since: int | None = None
) -> list[Video]:
    """Every listed video of the active YouTube accounts, with its history."""
    active = (
        "FROM videos JOIN accounts ON accounts.id = videos.account_id "
        "JOIN channels ON channels.id = accounts.channel_id "
        "WHERE accounts.platform = 'youtube' AND accounts.archived_at IS NULL "
        "AND channels.archived_at IS NULL AND videos.removed_at IS NULL "
    )
    found: dict[int, Video] = {}
    for row in conn.execute(
        "SELECT videos.id, accounts.channel_id, videos.account_id, videos.platform_id, "
        "videos.title, videos.thumbnail_url, videos.published_at, videos.duration_seconds, "
        "videos.format, "
        f"videos.views, videos.views_24h, videos.rising, videos.score, videos.synced_at {active}"
    ):
        synced = history.epoch(row["synced_at"])
        fresh = now - synced <= history.STALE_AFTER
        found[row["id"]] = Video(
            id=row["id"],
            channel_id=row["channel_id"],
            account_id=row["account_id"],
            platform_id=row["platform_id"],
            title=row["title"],
            thumbnail_url=row["thumbnail_url"],
            published=history.epoch(row["published_at"]),
            duration=row["duration_seconds"],
            format=row["format"],
            views=row["views"],
            views_24h=row["views_24h"] if fresh else None,
            rising=fresh and bool(row["rising"]),
            score=row["score"],
            synced=synced,
        )
    recent = "AND video_snapshots.taken_at >= ? " if history_since is not None else ""
    for row in conn.execute(
        "SELECT video_snapshots.video_id, taken_at, video_snapshots.views FROM video_snapshots "
        "JOIN videos AS listed ON listed.id = video_snapshots.video_id "
        f"WHERE video_snapshots.views IS NOT NULL AND listed.id IN (SELECT videos.id {active}) "
        f"{recent}ORDER BY video_snapshots.video_id, taken_at",
        (history_since,) if history_since is not None else (),
    ):
        found[row["video_id"]].points.append((row["taken_at"], row["views"]))
    return list(found.values())


def _tracked_since(videos: list[Video]) -> int | None:
    """When the history of all these videos' accounts had started."""
    first: dict[int, int] = {}
    for video in videos:
        if video.points:
            start = video.points[0][0]
            first[video.account_id] = min(start, first.get(video.account_id, start))
    return max(first.values()) if first else None


def _kpis(videos: list[Video], channels: int, now: int, window: int) -> dict:
    current = total_gain(videos, now - window, now)
    previous = total_gain(videos, now - 2 * window, now - window)
    published = [video for video in videos if video.published > now - window]
    return {
        "views": current[0] if videos else None,
        "views_complete": current[1],
        "views_change": _change(current, previous),
        "published": len(published),
        "published_previous": sum(now - 2 * window < v.published <= now - window for v in videos),
        "published_channels": len({video.channel_id for video in published}),
        "channels": channels,
        "rising": sum(video.rising for video in videos),
    }


def _age_text(seconds: int) -> str:
    hours = max(0, seconds) // HOUR
    if hours < 1:
        return "less than 1 h old"
    return f"{hours} h old" if hours < 48 else f"{hours // 24} days old"


def _count(value: int, noun: str) -> str:
    return f"{value:,} {noun}{'' if value == 1 else 's'}"


def _video_href(video: Video) -> str:
    return f"#/videos/{video.id}"


def _open_video(video: Video) -> dict:
    return {"label": "Open video", "href": _video_href(video)}


def _video_item(kind: str, video: Video, names: dict[int, str], now: int) -> dict:
    age = now - video.published
    if kind == "rising":
        title = f"“{video.title}” is taking off"
        detail = f"+{_count(video.views_24h or 0, 'view')} in 24 h, at least twice its usual day"
        if video.is_short:
            detail = f"Short · {detail}"
        action = _open_video(video)
    elif kind == "sinking":
        title = f"“{video.title}” is slower than your usual videos"
        detail = (
            f"{_age_text(age)} · {_count(video.views or 0, 'view')}, "
            f"×{video.score:.1f} your normal at this age"
        )
        action = _open_video(video)
    else:
        title = f"“{video.title}” is in its first 48 hours"
        views = "views hidden" if video.views is None else _count(video.views, "view")
        detail = f"{_age_text(age)} · {views} · watch the hourly curve"
        action = {"label": "Follow the launch", "href": _video_href(video)}
    return {
        "kind": kind,
        "title": title,
        "detail": detail,
        "channel": names[video.channel_id],
        "channel_id": video.channel_id,
        "thumbnail_url": video.thumbnail_url,
        "href": _video_href(video),
        "action": action,
    }


def _problem(
    title: str, detail: str, channel: str | None = None, channel_id: int | None = None
) -> dict:
    href = "#/settings" if channel is None else f"#/videos?channel={channel_id}"
    return {
        "kind": "problem",
        "title": title,
        "detail": detail,
        "channel": channel,
        "channel_id": channel_id,
        "thumbnail_url": None,
        "href": href,
        "action": {"label": "Open Settings" if channel is None else "See details", "href": href},
    }


_SEE_VIDEOS = {"href": "#/videos", "action": {"label": "See details", "href": "#/videos"}}


def _key_refused(error: str) -> bool:
    return error.startswith(("YouTube API error 400", "YouTube API error 403")) and (
        "key" in error.lower()
    )


def _problems(accounts: list[sqlite3.Row], auto_refresh: dict) -> tuple[list[dict], list[dict]]:
    """Technical problems: those that break the figures now, and the milder ones."""
    if not accounts:
        return [], []
    urgent: list[dict] = []
    failed = [account for account in accounts if account["videos_error"]]
    refused = next((a["videos_error"] for a in failed if _key_refused(a["videos_error"])), None)
    if refused:
        urgent.append(_problem("YouTube refused your API key", refused))
    # One line per error: a lost network or a spent quota hits every account at once.
    by_error: dict[str, list[sqlite3.Row]] = {}
    for account in failed:
        if not _key_refused(account["videos_error"]):
            by_error.setdefault(account["videos_error"], []).append(account)
    for error, channels in by_error.items():
        if len(channels) == 1:
            name = channels[0]["channel_name"]
            title = f"{name} could not be refreshed"
            urgent.append(_problem(title, error, name, channels[0]["channel_id"]))
        else:
            title = f"{len(channels)} accounts could not be refreshed"
            urgent.append(_problem(title, error) | _SEE_VIDEOS)
    run = auto_refresh["last_run"]
    # A refresh by hand since then has already made up for a failed automatic run.
    made_up = run is not None and any(
        (a["videos_synced_at"] or "") > (run["finished_at"] or run["started_at"]) for a in accounts
    )
    if not failed and run and run["ok"] is False and not made_up:
        urgent.append(_problem("The last automatic refresh failed", run["message"] or ""))
    mild = []
    if not auto_refresh["enabled"]:
        mild.append(_problem("Automatic refresh is off", auto_refresh["off_reason"] or ""))
    return urgent, mild


def _today(
    videos: list[Video],
    accounts: list[sqlite3.Row],
    names: dict[int, str],
    auto_refresh: dict,
    now: int,
    to_answer: tuple[int, int] = (0, 0),
    alerts: dict[int, launches.Launch] | None = None,
    limit: int | None = TODAY_LIMIT,
) -> list[dict]:
    """At most TODAY_LIMIT things worth acting on, most urgent first; one line per video.

    A launch below usual comes right after the problems: the sooner the title and thumbnail
    are checked, the more it helps."""
    alerts = alerts or {}
    alerted = [v for v in videos if v.id in alerts]
    rising = sorted((v for v in videos if v.rising), key=lambda v: -(v.views_24h or 0))
    sinking = sorted(
        (
            v
            for v in videos
            if not v.rising
            and v.id not in alerts
            and v.score is not None
            and v.score <= SINKING_SCORE
            and SINKING_MIN_AGE <= now - v.published < SINKING_MAX_AGE
            and now - v.synced <= history.STALE_AFTER
        ),
        key=lambda v: v.score,
    )
    listed = {v.id for v in rising + sinking + alerted}
    new = sorted(
        (v for v in videos if v.id not in listed and 0 <= now - v.published < LAUNCH_AGE),
        key=lambda v: -v.published,
    )
    urgent, mild = _problems(accounts, auto_refresh)
    items = list(urgent)
    items += [_launch_item(v, alerts[v.id], names) for v in alerted if not alerts[v.id].above]
    items += [_video_item("rising", video, names, now) for video in rising]
    items += [_launch_item(v, alerts[v.id], names) for v in alerted if alerts[v.id].above]
    for kind, found in (("sinking", sinking), ("launch", new)):
        items += [_video_item(kind, video, names, now) for video in found]
    if to_answer[0]:
        items.append(_comments_item(*to_answer))
    return (items + mild)[:limit]


def _launch_item(video: Video, launch: launches.Launch, names: dict[int, str]) -> dict:
    words = launches.describe(launch, video)
    return {
        "kind": words["kind"],
        "title": words["title"],
        "detail": words["detail"],
        "channel": names[video.channel_id],
        "channel_id": video.channel_id,
        "thumbnail_url": video.thumbnail_url,
        "href": _video_href(video),
        "action": words["action"],
    }


def _comments_item(total: int, questions: int) -> dict:
    detail = (
        f"{_count(questions, 'question')} among them" if questions else "No question among them"
    )
    return {
        "kind": "comments",
        "title": f"{_count(total, 'comment')} to answer",
        "detail": detail,
        "channel": None,
        "channel_id": None,
        "thumbnail_url": None,
        "href": "#/comments",
        "action": {"label": "See the comments", "href": "#/comments"},
    }


def _times(ratio: float) -> str:
    return f"{ratio:.1f}".removesuffix(".0")


def advice(videos: list[Video], now: int) -> dict:
    """One line on what works for a channel, from simple comparisons of its settled videos."""
    settled = [
        v
        for v in videos
        if v.views is not None and v.duration is not None and now - v.published >= ADVICE_MIN_AGE
    ]
    if len(settled) < ADVICE_MIN_GROUP:
        return {
            "title": "Next step",
            "text": f"ViewFlare compares formats once {ADVICE_MIN_GROUP} videos are over "
            "a week old.",
        }
    shorts = [v.views for v in settled if v.is_short]
    longs = [v.views for v in settled if not v.is_short]
    if min(len(shorts), len(longs)) >= ADVICE_MIN_GROUP:
        short, long = median(shorts), median(longs)
        for better, worse, text in (
            (long, short, "Long videos get about {}× the views of your Shorts here."),
            (short, long, "Shorts get about {}× the views of your long videos here."),
        ):
            if worse > 0 and better / worse >= ADVICE_FORMAT_RATIO:
                return {"title": "Make more of this", "text": text.format(_times(better / worse))}
    typical = median(v.views for v in settled)
    best: tuple[float, str] | None = None
    for label, *bucket in BUCKETS:
        group = [v.views for v in settled if v.in_bucket(*bucket)]
        if typical > 0 and ADVICE_MIN_GROUP <= len(group) < len(settled):
            ratio = median(group) / typical
            if ratio >= ADVICE_BUCKET_RATIO and (best is None or ratio > best[0]):
                best = ratio, label
    if best:
        return {
            "title": "Make more of this",
            "text": f"{best[1]} get about {_times(best[0])}× your channel's typical views.",
        }
    return {
        "title": "Next step",
        "text": "No format or length stands out yet. Try a different length and compare.",
    }


def _star(videos: list[Video], now: int) -> dict | None:
    """The month's video furthest above the channel's normal; without a score, the most viewed."""
    recent = [v for v in videos if v.published > now - MONTH]
    scored = [v for v in recent if v.score is not None]
    if scored:
        label, best = "Star of the month", max(scored, key=lambda v: v.score)
    else:
        pool = recent or videos
        viewed = [v for v in pool if v.views is not None]
        if not viewed:
            return None
        label = "Star of the month" if recent else "Most viewed ever"
        best = max(viewed, key=lambda v: v.views)
    return {
        "label": label,
        "title": best.title,
        "thumbnail_url": best.thumbnail_url,
        "video_id": best.id,
        "views": best.views,
        "score": best.score if scored else None,
    }


def _daily_views(videos: list[Video], now: int, days_back: int) -> list[list[int]]:
    """[end of day, views gained that day] for each of the last days the history covers."""
    since = _tracked_since(videos)
    if since is None:
        return []
    days = []
    for back in range(days_back - 1, -1, -1):
        end = now - back * DAY
        if end - DAY >= since:
            value, complete = total_gain(videos, end - DAY, end)
            if complete and value is not None:
                days.append([end, value])
    return days


def _card(
    channel: sqlite3.Row,
    accounts: list[sqlite3.Row],
    videos: list[Video],
    now: int,
    show_emails: bool = True,
    show_publishing_time: bool = True,
    days: int = 30,
) -> dict:
    window = days * DAY
    current = total_gain(videos, now - window, now)
    change = _change(current, total_gain(videos, now - 2 * window, now - window))
    if not accounts:
        momentum = "no_youtube"
    elif len(videos) < MIN_VIDEOS:
        momentum = "new"
    elif change is None:
        momentum = "unknown"
    elif change >= STEADY:
        momentum = "up"
    elif change <= -STEADY:
        momentum = "down"
    else:
        momentum = "steady"
    counts = [account["subscribers"] for account in accounts]
    enough = len(videos) >= MIN_VIDEOS
    return {
        "id": channel["id"],
        "name": channel["name"],
        "avatar_url": channel["avatar_url"],
        "momentum": momentum,
        "change": change,
        "views": current[0] if videos else None,
        "views_complete": current[1],
        "video_count": len(videos),
        "new_videos": sum(v.published > now - window for v in videos),
        "daily_views": _daily_views(videos, now, days),
        "star": _star(videos, now) if enough else None,
        "advice": advice(videos, now) if enough else None,
        "publishing_time": (
            publishing_time.recommend(videos, now) if accounts and show_publishing_time else None
        ),
        "subscribers": sum(counts) if counts and None not in counts else None,
        "subscribers_goal": GOAL_SUBSCRIBERS,
        "min_videos": MIN_VIDEOS,
        # None until the mailbox was read, and while the feature is off for the channel.
        "unread_emails": channel["emails_unread"] if show_emails else None,
    }


def monthly_change(videos: list[Video], now: int, current: tuple[int | None, bool]) -> float | None:
    return _change(current, total_gain(videos, now - 2 * MONTH, now - MONTH))


def _active_channels(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT id, name, avatar_url, emails_unread FROM channels WHERE archived_at IS NULL "
        "ORDER BY created_at, id"
    ).fetchall()


def _youtube_accounts(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT accounts.id, accounts.channel_id, channels.name AS channel_name, "
        "accounts.subscribers, accounts.videos_synced_at, accounts.videos_error FROM accounts "
        "JOIN channels ON channels.id = accounts.channel_id "
        "WHERE accounts.platform = 'youtube' AND accounts.platform_id IS NOT NULL "
        "AND accounts.archived_at IS NULL AND channels.archived_at IS NULL "
        "ORDER BY accounts.id"
    ).fetchall()


def channel_menu(conn: sqlite3.Connection, auto_refresh: dict, now: int) -> list[dict]:
    """The active channels for the shared filter, each flagged when the Today list would
    have something to do for it."""
    channels = _active_channels(conn)
    videos = _load_videos(conn, now)
    items = _today(
        videos,
        _youtube_accounts(conn),
        {channel["id"]: channel["name"] for channel in channels},
        auto_refresh,
        now,
        alerts=launches.find(
            videos,
            now,
            features.disabled_channels(conn, launches.FEATURE),
            launch_estimates(conn),
        ),
        limit=None,
    )
    busy = {item["channel_id"] for item in items}
    busy |= {channel["id"] for channel in channels if comments.counts(conn, channel["id"])[0]}
    return [
        {
            "id": channel["id"],
            "name": channel["name"],
            "avatar_url": channel["avatar_url"],
            "needs_look": channel["id"] in busy,
        }
        for channel in channels
    ]


def build(
    conn: sqlite3.Connection,
    auto_refresh: dict,
    now: int,
    channel_id: int | None = None,
    days: int = 28,
) -> dict:
    """Everything the Overview page shows, over `days`, for one channel or all of them.
    A `channel_id` that is unknown or archived means all of them."""
    channels = _active_channels(conn)
    accounts = _youtube_accounts(conn)
    videos = _load_videos(conn, now)
    if channel_id in {channel["id"] for channel in channels}:
        channels = [c for c in channels if c["id"] == channel_id]
        accounts = [a for a in accounts if a["channel_id"] == channel_id]
        videos = [v for v in videos if v.channel_id == channel_id]
    else:
        channel_id = None
    names = {channel["id"]: channel["name"] for channel in channels}
    emails_off = features.disabled_channels(conn, emails.FEATURE)
    publishing_time_off = features.disabled_channels(conn, publishing_time.FEATURE)
    cards = [
        _card(
            channel,
            [a for a in accounts if a["channel_id"] == channel["id"]],
            [v for v in videos if v.channel_id == channel["id"]],
            now,
            show_emails=channel["id"] not in emails_off,
            show_publishing_time=channel["id"] not in publishing_time_off,
            days=days,
        )
        for channel in channels
    ]
    # Billing: channels with enough videos first, then by views gained over the period.
    cards.sort(key=lambda c: (c["video_count"] < MIN_VIDEOS, -(c["views"] or 0)))
    synced = [a["videos_synced_at"] for a in accounts if a["videos_synced_at"]]
    return {
        # The oldest refresh among the accounts: no figure on the page is older than this.
        "updated_at": min(synced) if synced else None,
        "next_run_at": auto_refresh["next_run_at"],
        "youtube_accounts": len(accounts),
        "kpis": _kpis(videos, len(channels), now, days * DAY),
        "today": _today(
            videos,
            accounts,
            names,
            auto_refresh,
            now,
            comments.counts(conn, channel_id),
            launches.find(
                videos,
                now,
                features.disabled_channels(conn, launches.FEATURE),
                launch_estimates(conn),
            ),
        ),
        "channels": cards,
    }
