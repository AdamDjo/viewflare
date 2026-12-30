"""Plain channel and video verdicts from figures ViewFlare already stores."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import median

from viewflare.analytics import overview
from viewflare.content import history
from viewflare.content.history import DAY, SCORE_MIN_PEERS, epoch
from viewflare.content.videos import QUOTA_TIMEZONE
from viewflare.core import features, switch
from viewflare.core.db import Connection, Row

RECENT = 30 * DAY
FRESH = 7 * DAY
REPORT_DAYS = (4, 3, 2)
MIN_IMPRESSIONS_FOR_CTR = 100
MIN_VIEWS_FOR_WATCH = 20
BEST_SCORE = 1.5

REACH = "insights_reach"
CLICKS = "insights_clicks"
WATCH = "insights_watch"
BEST = "insights_best"
DIAGNOSTICS = (REACH, CLICKS, WATCH)


@dataclass(frozen=True)
class Metrics:
    shown: int | None = None
    clicked: float | None = None
    watched: float | None = None


def _signals(conn: Connection, videos: list[overview.Video], now: int) -> dict[int, Metrics]:
    """Compare reach in three common report days, all after a video's release."""
    if not videos:
        return {}
    # Reporting API dates start at midnight Pacific time, as does YouTube's quota day.
    today = datetime.fromtimestamp(now, QUOTA_TIMEZONE).date()
    dates = [today - timedelta(days=offset) for offset in REPORT_DAYS]
    report_days = [day.strftime("%Y%m%d") for day in dates]
    start = int(datetime.combine(dates[0], datetime.min.time(), QUOTA_TIMEZONE).timestamp())
    ids = [video.id for video in videos]
    reach = {
        row["video_id"]: row
        for row in conn.execute(
            "SELECT v.id AS video_id, sum(r.impressions) AS shown, sum(r.clicks) AS clicks "
            "FROM videos v JOIN video_reach_days r ON r.account_id = v.account_id "
            "AND r.video_platform_id = v.platform_id AND r.day IN (%s, %s, %s) "
            "WHERE v.id = ANY(%s::bigint[]) "
            "GROUP BY v.id HAVING count(*) = 3",
            (*report_days, ids),
        )
    }
    watch = {
        row["video_id"]: row
        for row in conn.execute(
            "SELECT s.video_id, s.avg_view_seconds, s.updated_at FROM video_studio_stats s "
            "WHERE s.video_id = ANY(%s::bigint[]) AND s.avg_view_seconds IS NOT NULL",
            (ids,),
        )
    }
    result = {}
    for video in videos:
        daily = reach.get(video.id)
        average = watch.get(video.id)
        shown = daily["shown"] if daily is not None and video.published <= start else None
        clicked = daily["clicks"] / shown if shown and shown >= MIN_IMPRESSIONS_FOR_CTR else None
        watched = None
        if (
            average is not None
            and now - epoch(average["updated_at"]) <= FRESH
            and video.duration
            and (video.views or 0) >= MIN_VIEWS_FOR_WATCH
        ):
            watched = average["avg_view_seconds"] / video.duration
        result[video.id] = Metrics(shown, clicked, watched)
    return result


def _compare(
    actual: float | None, others: list[float | None], floor: float
) -> tuple[float, float, int, float] | None:
    values = [value for value in others if value is not None]
    if actual is None or len(values) < SCORE_MIN_PEERS:
        return None
    typical = median(values)
    gap = abs(actual - typical)
    if gap < max(floor, typical * 0.30):
        return None
    return actual, typical, len(values), gap / max(typical, floor)


def _age_group(age: int) -> int:
    return 0 if age < 7 * DAY else 1 if age < 14 * DAY else 2


def _diagnoses(
    videos: list[overview.Video], metrics: dict[int, Metrics], enabled: dict[str, bool], now: int
) -> list[tuple[float, dict]]:
    groups: dict[tuple[int, bool, int], list[overview.Video]] = defaultdict(list)
    for video in videos:
        if video.duration and 2 * DAY <= now - video.published < RECENT:
            groups[video.account_id, video.is_short, _age_group(now - video.published)].append(
                video
            )

    results = []
    for group in groups.values():
        if len(group) <= SCORE_MIN_PEERS:
            continue
        for video in group:
            own = metrics[video.id]
            peers = [metrics[other.id] for other in group if other.id != video.id]
            comparisons = (
                ("reach", REACH, own.shown, [peer.shown for peer in peers], 15),
                # A Short is met in the feed: its click rate gives no finding.
                (
                    "clicks",
                    CLICKS,
                    None if video.is_short else own.clicked,
                    [peer.clicked for peer in peers],
                    0.01,
                ),
                ("watch", WATCH, own.watched, [peer.watched for peer in peers], 0.08),
            )
            candidates = []
            for kind, key, actual, others, floor in comparisons:
                comparison = _compare(actual, others, floor) if enabled[key] else None
                if comparison is None:
                    continue
                value, typical, count, strength = comparison
                action = value < typical
                candidates.append(
                    (
                        strength,
                        {
                            "kind": kind,
                            "action": action,
                            "title": video.title,
                            "url": video.url,
                            "video_id": video.id,
                            "value": value,
                            "typical": typical,
                            "peers": count,
                            "format": "shorts" if video.is_short else "long",
                        },
                    )
                )
                # The first weaker step is the earliest place to investigate.
                if action:
                    candidates = candidates[-1:]
                    break
            if candidates:
                results.append(max(candidates, key=lambda candidate: candidate[0]))
    return sorted(results, key=lambda item: (item[1]["action"], item[0]), reverse=True)


def _best(videos: list[overview.Video], now: int) -> dict | None:
    top = sorted(
        (
            video
            for video in videos
            if (
                video.score is not None
                and video.score >= BEST_SCORE
                and history.stands_out(video.score, video.score_low, video.score_high) > 0
                and video.duration
                and 2 * DAY <= now - video.published < RECENT
                and now - video.synced <= FRESH
                and video.points
                and video.points[-1][0] == video.synced
            )
        ),
        key=lambda video: video.score or 0,
        reverse=True,
    )[:3]
    if not top:
        return None
    lengths = Counter(
        label for video in top for label, *bucket in overview.BUCKETS if video.in_bucket(*bucket)
    )
    common, count = lengths.most_common(1)[0] if lengths else (None, 0)
    return {
        "kind": "best",
        "common": common if count >= 2 else None,
        # Whether there is another format to choose from: else "make a Short" says nothing.
        "mixed": len({video.is_short for video in videos}) > 1,
        "videos": [
            {"title": video.title, "url": video.url, "video_id": video.id, "score": video.score}
            for video in top
        ],
    }


def build(conn: Connection, now: int) -> list[dict]:
    off = switch.off_channels(conn)
    channels = [
        channel
        for channel in conn.execute(
            "SELECT id, name, avatar_url FROM channels WHERE user_id = viewflare_user_id() "
            "AND archived_at IS NULL "
            "ORDER BY created_at, id"
        )
        if channel["id"] not in off
    ]
    states = features.enabled_for_many(conn, [channel["id"] for channel in channels])
    accounts: dict[int, dict[int, bool]] = defaultdict(dict)
    for row in conn.execute(
        "SELECT a.id, a.channel_id, "
        "g.account_id IS NOT NULL AND NOT g.needs_reconnect AS connected "
        "FROM accounts a JOIN channels c ON c.id = a.channel_id "
        "LEFT JOIN google_connections g ON g.account_id = a.id "
        "WHERE a.user_id = viewflare_user_id() AND a.platform = 'youtube' "
        "AND a.platform_id IS NOT NULL "
        "AND a.archived_at IS NULL AND c.archived_at IS NULL ORDER BY a.id"
    ):
        accounts[row["channel_id"]][row["id"]] = bool(row["connected"])

    grouped: dict[int, list[overview.Video]] = defaultdict(list)
    for video in overview._load_videos(conn, now, now - 2 * overview.MONTH - overview.BOUNDARY_GAP):
        if video.channel_id in off:
            continue
        grouped[video.channel_id].append(video)
    metrics = _signals(
        conn,
        [
            video
            for videos in grouped.values()
            for video in videos
            if now - RECENT <= video.published <= now
            and accounts[video.channel_id].get(video.account_id)
            and states[video.channel_id]["studio_metrics"]
            and any(states[video.channel_id][key] for key in DIAGNOSTICS)
        ],
        now,
    )

    return [
        _card(
            channel,
            accounts[channel["id"]],
            grouped[channel["id"]],
            states[channel["id"]],
            metrics,
            now,
        )
        for channel in channels
    ]


def _card(
    channel: Row,
    accounts: dict[int, bool],
    videos: list[overview.Video],
    enabled: dict[str, bool],
    metrics: dict[int, Metrics],
    now: int,
) -> dict:
    studio_state = "ready"
    if not accounts:
        studio_state = "no_youtube"
    elif not any(enabled[key] for key in (*DIAGNOSTICS, BEST)):
        studio_state = "off"
    elif not any(accounts.values()):
        studio_state = "connect"
    elif not enabled["studio_metrics"] and any(enabled[key] for key in DIAGNOSTICS):
        studio_state = "studio_off"
    elif not all(accounts.values()) and any(enabled[key] for key in DIAGNOSTICS):
        studio_state = "partial"

    current = overview.total_gain(videos, now - overview.MONTH, now)
    change = (
        overview.monthly_change(videos, now, current)
        if len(videos) >= overview.MIN_VIDEOS
        else None
    )
    available = studio_state in {"ready", "partial", "studio_off"}
    best = (
        _best([video for video in videos if accounts.get(video.account_id)], now)
        if available and enabled[BEST] and enabled["stats_history"]
        else None
    )
    diagnoses = _diagnoses(
        [video for video in videos if video.id in metrics], metrics, enabled, now
    )
    findings = [finding for _, finding in diagnoses[: 3 - bool(best)]]
    if best:
        findings.append(best)

    state = "early"
    if available and change is not None and change >= overview.STEADY:
        state = "growing"
    elif available and (change is not None or any(finding.get("action") for finding in findings)):
        state = "watch"
    return {
        "id": channel["id"],
        "name": channel["name"],
        "avatar_url": channel["avatar_url"],
        "state": state,
        "studio_state": studio_state,
        "findings": findings,
    }
