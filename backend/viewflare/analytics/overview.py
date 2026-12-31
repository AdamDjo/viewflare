"""The Overview page: what to act on today, and how each channel is doing.

Everything is computed from the stored videos and their history: reading it never calls
a platform. A figure the history cannot support yet is None, never a guess.
"""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from statistics import median

from viewflare.analytics import channel_analytics, growth, launches, publishing_time, verdict
from viewflare.analytics.launch_history import estimates as launch_estimates
from viewflare.content import history
from viewflare.content.history import DAY, HOUR
from viewflare.core import features, switch
from viewflare.core.db import Connection, Row
from viewflare.inbox import comments, emails

WEEK = 7 * DAY
MONTH = 30 * DAY

# A window is only complete when snapshots are close to both its ends. Old history keeps one
# snapshot a day, so two of them can be almost two days apart.
BOUNDARY_GAP = 2 * DAY
END_GAP = DAY

TODAY_LIMIT = 3
SINKING_MAX_AGE = 7 * DAY
# Younger than this, a handful of views swings the score too much to call a video slow.
SINKING_MIN_AGE = 6 * HOUR
SINKING_SCORE = 0.6

# A channel needs this many videos before it has a "normal" to compare with.
MIN_VIDEOS = verdict.MIN_VIDEOS
# Month over month, a change within this share reads as steady.
STEADY = verdict.STEADY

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
    # The quarters of the usual, on the scale of `score`.
    score_low: float | None = None
    score_high: float | None = None
    # For a video read once a day: the age of its last reading.
    lag: int = 0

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
    # A video read once a day is measured up to its last reading. Every window moves by as
    # much, so that two of them never count the same hours.
    start, end = start - video.lag, end - video.lag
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


def _load_videos(conn: Connection, now: int, history_since: int | None = None) -> list[Video]:
    """Every listed video of the active YouTube accounts, with its history."""
    if not switch.network_on(conn, "youtube"):
        return []
    active = (
        "FROM videos JOIN accounts ON accounts.id = videos.account_id "
        "JOIN channels ON channels.id = accounts.channel_id "
        "WHERE accounts.user_id = viewflare_user_id() AND accounts.platform = 'youtube' "
        "AND accounts.archived_at IS NULL "
        "AND channels.archived_at IS NULL AND videos.removed_at IS NULL "
    )
    found: dict[int, Video] = {}
    for row in conn.execute(
        "SELECT videos.id, accounts.channel_id, videos.account_id, videos.platform_id, "
        "videos.title, videos.thumbnail_url, videos.published_at, videos.duration_seconds, "
        "videos.format, "
        f"videos.views, videos.views_24h, videos.rising, videos.score, "
        f"videos.score_low, videos.score_high, videos.synced_at {active} ORDER BY videos.id"
    ):
        synced = history.epoch(row["synced_at"])
        published = history.epoch(row["published_at"])
        fresh = now - synced <= history.stale_after(published, synced)
        found[row["id"]] = Video(
            id=row["id"],
            channel_id=row["channel_id"],
            account_id=row["account_id"],
            platform_id=row["platform_id"],
            title=row["title"],
            thumbnail_url=row["thumbnail_url"],
            published=published,
            duration=row["duration_seconds"],
            format=row["format"],
            views=row["views"],
            views_24h=row["views_24h"] if fresh else None,
            rising=fresh and bool(row["rising"]),
            score=row["score"],
            score_low=row["score_low"],
            score_high=row["score_high"],
            synced=synced,
        )
    recent = "AND video_snapshots.taken_at >= %s " if history_since is not None else ""
    for row in conn.execute(
        "SELECT video_snapshots.video_id, taken_at, video_snapshots.views FROM video_snapshots "
        "JOIN videos AS listed ON listed.id = video_snapshots.video_id "
        f"WHERE video_snapshots.views IS NOT NULL AND listed.id IN (SELECT videos.id {active}) "
        f"{recent}ORDER BY video_snapshots.video_id, taken_at",
        (history_since,) if history_since is not None else (),
    ):
        found[row["video_id"]].points.append((row["taken_at"], row["views"]))
    for video in found.values():
        if video.points and history.read_daily(video.published, video.synced):
            lag = now - video.points[-1][0]
            video.lag = lag if 0 < lag <= history.DAILY_STALE_AFTER else 0
    return list(found.values())


def _tracked_since(videos: list[Video]) -> int | None:
    """When the history of all these videos' accounts had started."""
    first: dict[int, int] = {}
    for video in videos:
        if video.points:
            start = video.points[0][0]
            first[video.account_id] = min(start, first.get(video.account_id, start))
    return max(first.values()) if first else None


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
    else:
        title = f"“{video.title}” is slower than your usual videos"
        detail = (
            f"{_age_text(age)} · {_count(video.views or 0, 'view')}, "
            f"×{video.score:.1f} your normal at this age"
        )
        action = _open_video(video)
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


def _problems(
    accounts: list[Row], auto_refresh: dict, off: set[int] = frozenset()
) -> tuple[list[dict], list[dict]]:
    """Technical problems: those that break the figures now, and the milder ones. A channel in
    `off` gets no line of its own; what concerns the whole app is said all the same."""
    if not accounts:
        return [], []
    urgent: list[dict] = []
    failed = [account for account in accounts if account["videos_error"]]
    refused = next((a["videos_error"] for a in failed if _key_refused(a["videos_error"])), None)
    if refused:
        urgent.append(_problem("YouTube refused your API key", refused))
    # One line per error: a lost network or a spent quota hits every account at once.
    by_error: dict[str, list[Row]] = {}
    for account in failed:
        if account["channel_id"] not in off and not _key_refused(account["videos_error"]):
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
    if auto_refresh.get("delay"):
        urgent.append(_problem(auto_refresh["delay"], ""))
    mild = []
    if not auto_refresh["enabled"]:
        mild.append(_problem("Automatic refresh is off", auto_refresh["off_reason"] or ""))
    return urgent, mild


def _today(
    videos: list[Video],
    accounts: list[Row],
    names: dict[int, str],
    auto_refresh: dict,
    now: int,
    to_answer: tuple[int, int] = (0, 0),
    alerts: dict[int, launches.Launch] | None = None,
    limit: int | None = TODAY_LIMIT,
    off: set[int] = frozenset(),
) -> list[dict]:
    """At most TODAY_LIMIT things worth acting on, most urgent first; one line per video.

    A launch below usual comes right after the problems: the sooner the title and thumbnail
    are checked, the more it helps."""
    videos = [v for v in videos if v.channel_id not in off]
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
            and history.stands_out(v.score, v.score_low, v.score_high) < 0
            and SINKING_MIN_AGE <= now - v.published < SINKING_MAX_AGE
            and now - v.synced <= history.STALE_AFTER
        ),
        key=lambda v: v.score,
    )
    urgent, mild = _problems(accounts, auto_refresh, off)
    items = list(urgent)
    items += [_launch_item(v, alerts[v.id], names) for v in alerted if not alerts[v.id].above]
    items += [_video_item("rising", video, names, now) for video in rising]
    items += [_launch_item(v, alerts[v.id], names) for v in alerted if alerts[v.id].above]
    items += [_video_item("sinking", video, names, now) for video in sinking]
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
        "href": "#/inbox",
        "action": {"label": "See the comments", "href": "#/inbox"},
    }


def _times(ratio: float) -> str:
    return f"{ratio:.1f}".removesuffix(".0")


def _moment(videos: list[Video], now: int, days: int) -> dict | None:
    """The one video to look at: the fastest rising one; else the period's video furthest
    above the channel's normal; else the most viewed."""
    rising = [v for v in videos if v.rising]
    recent = [v for v in videos if v.published > now - days * DAY]
    scored = [v for v in recent if v.score is not None]
    viewed = [v for v in recent if v.views is not None]
    if rising:
        best = max(rising, key=lambda v: v.views_24h or 0)
        reason = f"Rising now: +{_count(best.views_24h or 0, 'view')} in 24 h"
    elif scored:
        best = max(scored, key=lambda v: v.score)
        reason = f"×{best.score:.1f} your normal · published in the last {days} days"
    else:
        pool = viewed or [v for v in videos if v.views is not None]
        if not pool:
            return None
        best = max(pool, key=lambda v: v.views)
        when = f"of the last {days} days" if viewed else "ever"
        reason = f"Most viewed {when}: {_count(best.views, 'view')}"
    return {
        "video_id": best.id,
        "channel_id": best.channel_id,
        "title": best.title,
        "thumbnail_url": best.thumbnail_url,
        "reason": reason,
    }


def _daily_views(videos: list[Video], now: int, days_back: int) -> list[list]:
    """[day, views gained in the 24 h ending that day] for each of the last days the public
    history covers."""
    since = _tracked_since(videos)
    if since is None:
        return []
    days = []
    for back in range(days_back - 1, -1, -1):
        end = now - back * DAY
        if end - DAY >= since:
            value, complete = total_gain(videos, end - DAY, end)
            if complete and value is not None:
                days.append([datetime.fromtimestamp(end, UTC).date().isoformat(), value])
    return days


def _public_figures(videos: list[Video], now: int, days: int) -> dict:
    """The same figures as `channel_analytics.period_figures`, from the public view counts
    ViewFlare has recorded. They know nothing about subscribers lost."""
    window = days * DAY
    current = total_gain(videos, now - window, now)
    since = _tracked_since(videos)
    weeks = []
    end = now - window
    while since is not None and len(weeks) < verdict.USUAL_WEEKS and end - 7 * DAY >= since:
        value, complete = total_gain(videos, end - 7 * DAY, end)
        if complete and value is not None:
            weeks.append(value)
        end -= 7 * DAY
    usual = None
    if current[1] and len(weeks) >= verdict.MIN_WEEKS:
        usual = median(weeks) * days / 7
    ready = None
    if since is not None:
        ready = datetime.fromtimestamp(since + window + verdict.MIN_WEEKS * 7 * DAY, UTC).date()
    today = datetime.fromtimestamp(now, UTC).date()
    return {
        "comparable_from": ready if ready and ready > today else None,
        "through": None,
        "start": (today - timedelta(days=days)).isoformat(),
        "views": current[0] if videos else None,
        "views_complete": current[1],
        "usual": usual if videos else None,
        "net_subscribers": None,
        "daily_views": _daily_views(videos, now, days),
    }


def _one_hit(videos: list[Video], views: int | None, begin: int, end: int) -> tuple | None:
    """The video that brought most of the period's views, with what it brought; None when no
    single one did, or the history does not say."""
    if not views or views < verdict.MIN_VIEWS:
        return None
    found = []
    for video in videos:
        value, complete = total_gain([video], begin, end)
        if complete and value is not None:
            found.append((value, video))
    if not found:
        return None
    value, video = max(found, key=lambda item: item[0])
    return (video, value) if value * 2 > views else None


def _news(
    word: str,
    reason: str,
    figures: dict,
    videos: list[Video],
    now: int,
    days: int,
) -> tuple[str, str]:
    """The verdict, unless something else matters more than the period against its usual."""
    latest = max((video.published for video in videos), default=None)
    silent = latest is not None and now - latest >= verdict.SILENT_DAYS * DAY
    if silent and word in (verdict.TOO_EARLY, verdict.QUIET):
        since = datetime.fromtimestamp(latest, UTC).date()
        return verdict.NO_NEW_VIDEO, f"No new video since {_date(since)}"
    if word not in (verdict.GROWING, verdict.STEADY_WORD, verdict.SLOWING):
        return word, reason
    begin = history.epoch(f"{figures['start']}T00:00:00Z")
    through = figures["through"]
    end = min(now, history.epoch(f"{through}T00:00:00Z") + DAY) if through else now
    hit = _one_hit(videos, figures["views"], begin, end)
    if hit:
        video, gained = hit
        said = f"mostly one video: {video.title}"
        # Growing only thanks to that video is not the channel growing.
        rest = verdict.word_for(figures["views"] - gained, figures["usual"])
        if word == verdict.GROWING and rest != verdict.GROWING:
            return verdict.ONE_VIDEO, f"Mostly one video: {video.title}"
        reason = f"{reason} · {said}"
    if word != verdict.SLOWING:
        dropped = verdict.slowing_since(figures["daily_views"])
        if dropped:
            return verdict.SLOWING_LATELY, f"{reason} · slowing since {_date(dropped)}"
    return word, reason


def _date(day: date) -> str:
    return f"{day:%b} {day.day}"


def _about_rises(cards: list[dict], videos: list[Video], now: int) -> dict:
    """What the top of Overview must know beside the steps: what a rise of views or
    impressions comes with, and the channels without a new video."""
    fading = {}
    for card in cards:
        reason = card["verdict"]["reason"]
        if card["verdict"]["word"] == verdict.SLOWING_LATELY:
            fading[card["id"]] = reason.split(" · ")[-1]
        elif "ostly one video" in reason:
            fading[card["id"]] = "mostly one video"
    latest: dict[int, int] = {}
    for video in videos:
        latest[video.channel_id] = max(latest.get(video.channel_id, 0), video.published)
    silent = {found for found, at in latest.items() if now - at >= verdict.SILENT_DAYS * DAY}
    return {"fading": fading, "silent": silent}


def _off_card(card: dict) -> dict:
    """The card of a channel that is off: its figures, and nothing concluded from them."""
    concluded = ("verdict", "change", "video", "publishing_time")
    return card | {"off": True} | dict.fromkeys(concluded)


def _card(
    conn: Connection,
    channel: Row,
    accounts: list[Row],
    videos: list[Video],
    now: int,
    *,
    days: int,
    studio: bool = True,
    show_emails: bool = True,
    show_publishing_time: bool = True,
) -> dict:
    google = (
        channel_analytics.period_figures(conn, [a["id"] for a in accounts], days)
        if studio
        else None
    )
    # One source or the other: a comparison never mixes them.
    figures = google | {"views_complete": True} if google else _public_figures(videos, now, days)
    change = None
    if not accounts:
        word, reason = verdict.NO_YOUTUBE, "no YouTube account"
    else:
        word, reason = verdict.of(
            videos=len(videos),
            current=figures["views"],
            usual=figures["usual"],
            days=days,
            ready=None if figures["usual"] is not None else figures["comparable_from"],
        )
        compared = word in (verdict.GROWING, verdict.STEADY_WORD, verdict.SLOWING)
        word, reason = _news(word, reason, figures, videos, now, days)
        # A verdict that does not compare the period must not show a percentage either.
        if compared and word != verdict.ONE_VIDEO:
            change = verdict.percent(figures["usual"], figures["views"])
    counts = [account["subscribers"] for account in accounts]
    return {
        "id": channel["id"],
        "name": channel["name"],
        "avatar_url": channel["avatar_url"],
        "off": False,
        "source": None if not accounts else "google" if google else "public",
        # The last day Google's figures cover; None for the public ones.
        "through": figures["through"],
        "views": figures["views"] if accounts else None,
        "views_complete": figures["views_complete"],
        "change": change,
        "net_subscribers": figures["net_subscribers"],
        "verdict": {"word": word, "reason": reason},
        "daily_views": figures["daily_views"],
        "video": _moment(videos, now, days),
        "publishing_time": (
            publishing_time.recommend(videos, now) if accounts and show_publishing_time else None
        ),
        "subscribers": sum(counts) if counts and None not in counts else None,
        # None until the mailbox was read, and while the feature is off for the channel.
        "unread_emails": channel["emails_unread"] if show_emails else None,
    }


def monthly_change(videos: list[Video], now: int, current: tuple[int | None, bool]) -> float | None:
    return _change(current, total_gain(videos, now - 2 * MONTH, now - MONTH))


def _active_channels(conn: Connection) -> list[Row]:
    return conn.execute(
        f"SELECT id, name, {switch.avatar_sql(conn)}, emails_unread FROM channels "
        "WHERE user_id = viewflare_user_id() AND archived_at IS NULL "
        "ORDER BY created_at, id"
    ).fetchall()


def _youtube_accounts(conn: Connection) -> list[Row]:
    if not switch.network_on(conn, "youtube"):
        return []
    return conn.execute(
        "SELECT accounts.id, accounts.channel_id, channels.name AS channel_name, "
        "accounts.subscribers, accounts.videos_synced_at, accounts.videos_error FROM accounts "
        "JOIN channels ON channels.id = accounts.channel_id "
        "WHERE accounts.user_id = viewflare_user_id() AND accounts.platform = 'youtube' "
        "AND accounts.platform_id IS NOT NULL "
        "AND accounts.archived_at IS NULL AND channels.archived_at IS NULL "
        "ORDER BY accounts.id"
    ).fetchall()


def channel_menu(conn: Connection, auto_refresh: dict, now: int) -> list[dict]:
    """The active channels for the shared filter, each flagged when the Today list would
    have something to do for it."""
    channels = _active_channels(conn)
    off = switch.off_channels(conn)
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
        off=off,
    )
    busy = {item["channel_id"] for item in items}
    busy |= {
        channel["id"] for channel in channels if comments.counts(conn, channel["id"], skip=off)[0]
    }
    return [
        {
            "id": channel["id"],
            "name": channel["name"],
            "avatar_url": channel["avatar_url"],
            "needs_look": channel["id"] in busy,
            "off": channel["id"] in off,
        }
        for channel in channels
    ]


def build(
    conn: Connection,
    auto_refresh: dict,
    now: int,
    channel_id: int | None = None,
    days: int = 28,
) -> dict:
    """Everything the Overview page shows, over `days`, for one channel or all of them.
    A `channel_id` that is unknown or archived means all of them. All of them leaves out the
    channels that are off; one that is off, asked for by itself, has its figures only."""
    channels = _active_channels(conn)
    accounts = _youtube_accounts(conn)
    videos = _load_videos(conn, now)
    off = switch.off_channels(conn)
    left_out = 0
    if channel_id in {channel["id"] for channel in channels}:
        channels = [c for c in channels if c["id"] == channel_id]
        accounts = [a for a in accounts if a["channel_id"] == channel_id]
        videos = [v for v in videos if v.channel_id == channel_id]
    else:
        channel_id = None
        left_out = sum(channel["id"] in off for channel in channels)
        channels = [c for c in channels if c["id"] not in off]
        videos = [v for v in videos if v.channel_id not in off]
    names = {channel["id"]: channel["name"] for channel in channels}
    emails_off = features.disabled_channels(conn, emails.FEATURE)
    publishing_time_off = features.disabled_channels(conn, publishing_time.FEATURE)
    studio_off = features.disabled_channels(conn, channel_analytics.FEATURE)
    cards = [
        _card(
            conn,
            channel,
            [a for a in accounts if a["channel_id"] == channel["id"]],
            [v for v in videos if v.channel_id == channel["id"]],
            now,
            days=days,
            studio=channel["id"] not in studio_off,
            show_emails=channel["id"] not in emails_off,
            show_publishing_time=channel["id"] not in publishing_time_off,
        )
        for channel in channels
    ]
    cards = [_off_card(card) if card["id"] in off else card for card in cards]
    # What needs attention first, not the biggest channel: see `verdict.ORDER`.
    if channel_id is None:
        cards.sort(key=lambda c: verdict.rank(c["verdict"]["word"], c["change"]))
    moment = None if channel_id in off else _moment(videos, now, days)
    found = None
    if channel_id is None and switch.network_on(conn, "youtube"):
        found = growth.highlights(
            conn, days, moment=moment and moment["video_id"], **_about_rises(cards, videos, now)
        )
    synced = [a["videos_synced_at"] for a in accounts if a["videos_synced_at"]]
    return {
        # The oldest refresh among the accounts: no figure on the page is older than this.
        "updated_at": min(synced) if synced else None,
        "next_run_at": auto_refresh["next_run_at"],
        "youtube_accounts": len(accounts),
        # Channels missing from `channels` because they are off.
        "channels_off": left_out,
        "today": []
        if channel_id in off
        else _today(
            videos,
            accounts,
            names,
            auto_refresh,
            now,
            comments.counts(conn, channel_id, skip=off),
            launches.find(
                videos,
                now,
                features.disabled_channels(conn, launches.FEATURE),
                launch_estimates(conn),
            ),
            off=off,
        ),
        "moment": moment,
        # The clearest rise and problem among all channels; None on a single channel.
        "highlights": found,
        "channels": cards,
    }
