"""Instagram and TikTok figures, each network on its own.

Nothing here adds two networks together: a view is counted differently by each. A post is only
compared with the posts of its own channel, network and format. YouTube has its own modules.

Reads stored data only: it never calls a platform.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from viewflare.analytics import overview, video_verdict
from viewflare.content import history
from viewflare.content.history import DAY
from viewflare.core import switch
from viewflare.core.db import Connection, Row

# The networks handled here, in the order pages show them.
NETWORKS = ("instagram", "tiktok")
# What a network may give for a post. Reach is left out of totals: the same person reached by
# two posts would count twice.
METRICS = ("views", "likes", "comments", "shares", "saves")

# A connected YouTube account, or another network with at least one listed post.
_LISTED = (
    "FROM accounts JOIN channels ON channels.id = accounts.channel_id "
    "WHERE accounts.user_id = viewflare_user_id() AND accounts.archived_at IS NULL "
    "AND channels.archived_at IS NULL "
    "AND accounts.platform_id IS NOT NULL AND (accounts.platform = 'youtube' OR EXISTS "
    "(SELECT 1 FROM videos WHERE videos.account_id = accounts.id AND videos.removed_at IS NULL))"
)


def available(conn: Connection) -> dict[int, list[str]]:
    """The networks with something to show, by channel ID, YouTube first. Never one that is
    off."""
    off = switch.off_networks(conn)
    found: dict[int, set[str]] = defaultdict(set)
    for row in conn.execute(f"SELECT accounts.channel_id, accounts.platform {_LISTED}"):
        if row["platform"] not in off:
            found[row["channel_id"]].add(row["platform"])
    order = ("youtube", *NETWORKS)
    return {channel: [n for n in order if n in names] for channel, names in found.items()}


@dataclass
class _Series:
    """One figure of one post over time, as `overview.total_gain` reads it."""

    account_id: int
    published: int
    # The figure now; None when the network never gave it.
    views: int | None
    points: list[tuple[int, int]] = field(default_factory=list)
    # These networks are read every time.
    lag: int = 0


def _figure(series: list[_Series], now: int, days: int) -> tuple[int | None, bool]:
    """What the posts gained over the period, and whether the history covers all of it. None
    when the history is too short to say anything."""
    since = overview._tracked_since(series)
    if since is None:
        return None, False
    value, complete = overview.total_gain(series, now - days * DAY, now)
    if not complete and now - since < DAY:
        return None, False
    return value, complete


def summaries(conn: Connection, now: int, days: int) -> dict[int, list[dict]]:
    """Each channel's Instagram and TikTok figures over `days`, by channel ID. A metric a
    network gives for none of the posts is left out, never shown as 0."""
    off = switch.off_networks(conn)
    marks = ",".join(["%s"] * len(NETWORKS))
    where = (
        "FROM videos JOIN accounts ON accounts.id = videos.account_id "
        "JOIN channels ON channels.id = accounts.channel_id "
        f"WHERE accounts.user_id = viewflare_user_id() AND accounts.platform IN ({marks}) "
        "AND accounts.archived_at IS NULL "
        "AND channels.archived_at IS NULL AND videos.removed_at IS NULL"
    )
    posts: dict[tuple[int, str], list[Row]] = defaultdict(list)
    for row in conn.execute(
        "SELECT videos.id, videos.account_id, accounts.channel_id, accounts.platform, "
        "videos.published_at, videos.synced_at, videos.views, videos.likes, videos.comments, "
        f"videos.shares, videos.saves {where} ORDER BY videos.id",
        NETWORKS,
    ):
        if row["platform"] not in off:
            posts[row["channel_id"], row["platform"]].append(row)
    points: dict[int, list[Row]] = defaultdict(list)
    for row in conn.execute(
        "SELECT video_id, taken_at, views, likes, comments, shares, saves FROM video_snapshots "
        f"WHERE video_id IN (SELECT videos.id {where}) ORDER BY video_id, taken_at",
        NETWORKS,
    ):
        points[row["video_id"]].append(row)

    found: dict[int, list[dict]] = defaultdict(list)
    for (channel_id, network), rows in sorted(
        posts.items(), key=lambda item: NETWORKS.index(item[0][1])
    ):
        figures, partial, daily = {}, False, []
        for metric in METRICS:
            if all(row[metric] is None for row in rows):
                continue
            series = [
                _Series(
                    row["account_id"],
                    history.epoch(row["published_at"]),
                    row[metric],
                    [
                        (p["taken_at"], p[metric])
                        for p in points[row["id"]]
                        if p[metric] is not None
                    ],
                )
                for row in rows
            ]
            value, complete = _figure(series, now, days)
            figures[metric] = value
            partial |= value is not None and not complete
            if metric == "views":
                daily = overview._daily_views(series, now, days)
        start = now - days * DAY
        found[channel_id].append(
            {
                "network": network,
                "posts": sum(history.epoch(row["published_at"]) > start for row in rows),
                "figures": figures,
                "partial": partial,
                "daily_views": daily,
                # No figure of this network is older than this.
                "updated_at": min(row["synced_at"] for row in rows),
            }
        )
    return found


_KINDS = {
    ("instagram", "reel"): "reels",
    ("instagram", "carousel"): "carousels",
    ("instagram", "video"): "videos",
    ("instagram", "post"): "posts",
}


def judge(conn: Connection, account_ids: list[int], now: int) -> dict[int, video_verdict.Verdict]:
    """The verdict of every listed Instagram or TikTok post of these accounts, by video ID:
    its views against the latest settled posts of its channel, network and format, under the
    same minimum as YouTube. Channels that are off have none."""
    off = switch.off_channels(conn)
    hidden = switch.off_networks(conn)
    marks = ",".join(["%s"] * len(account_ids)) or "NULL"
    groups: dict[tuple[int, str, str | None], list[tuple[int, int, int | None]]]
    groups = defaultdict(list)
    for row in conn.execute(
        "SELECT videos.id, accounts.channel_id, accounts.platform, videos.media_type, "
        "videos.published_at, videos.views FROM videos "
        "JOIN accounts ON accounts.id = videos.account_id "
        f"WHERE videos.account_id IN ({marks}) AND videos.removed_at IS NULL "
        "ORDER BY videos.published_at DESC, videos.id",
        account_ids,
    ):
        if row["channel_id"] not in off and row["platform"] not in hidden:
            age = now - history.epoch(row["published_at"])
            groups[row["channel_id"], row["platform"], row["media_type"]].append(
                (row["id"], age, row["views"])
            )
    found = {}
    for (_, platform, media_type), posts in groups.items():
        kind = _KINDS.get((platform, media_type), "videos")
        settled = [
            (video_id, views)
            for video_id, age, views in posts
            if age >= video_verdict.SETTLED_AGE and views is not None
        ]
        for video_id, age, views in posts:
            peers = [value for other, value in settled if other != video_id]
            found[video_id] = _verdict(age, views, peers[: history.SCORE_PEERS], kind)
    return found


def _verdict(age: int, views: int | None, peers: list[int], kind: str) -> video_verdict.Verdict:
    """`peers` are the views of the latest other posts of the same format, a week old or more."""
    make = video_verdict.Verdict
    if age < video_verdict.SETTLED_AGE:
        return make(video_verdict.TOO_EARLY, "Compared once it is a week old.")
    if views is None:
        return make(video_verdict.TOO_EARLY, "No view count for this post.")
    if len(peers) < video_verdict.MIN_PEERS:
        return make(video_verdict.TOO_EARLY, f"Not enough {kind} of this channel yet.")
    low, usual, high = history.usual_range(peers)
    if usual <= 0:
        return make(video_verdict.TOO_EARLY, f"Not enough views on other {kind} yet.")
    share = views / usual
    side = history.stands_out(share, low / usual, high / usual)
    number = f"{share:.1f}\u00d7 its usual views"
    others = f"this channel's other {kind} on this network"
    if side < 0:
        return make(video_verdict.SLOW, f"Far fewer views than {others}.", number)
    if side > 0:
        return make(video_verdict.STRONG, f"Far more views than {others}.", number)
    return make(video_verdict.NORMAL, f"About as many views as {others}.", number)
