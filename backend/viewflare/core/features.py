"""Optional features that can be turned on or off for each channel.

REGISTRY is the single list of feature keys. A feature added later (launch alert, Discord
summary, insights...) adds one entry here, and every job that runs it asks `is_enabled`
before doing any work or calling any API for a channel.

Only choices are stored, in `channel_features`; a feature nobody switched is on, so
existing channels behave as before.
"""

from __future__ import annotations

from dataclasses import dataclass

from viewflare.core.db import Connection


@dataclass(frozen=True)
class Feature:
    key: str
    label: str
    description: str


REGISTRY: dict[str, Feature] = {
    feature.key: feature
    for feature in (
        Feature(
            "video_stats",
            "Update video numbers",
            "Get views, likes and comments from YouTube, Instagram and TikTok every hour.",
        ),
        Feature(
            "stats_history",
            "Keep the history",
            "Save the numbers at each update to show gains and trends.",
        ),
        Feature(
            "launch_alert",
            "Launch alert",
            "Compare a new video's first 24 hours with your usual launch, and say when it is "
            "clearly above or below.",
        ),
        Feature(
            "publishing_time",
            "Best time to post",
            "Suggest a publishing window from views around the first day.",
        ),
        Feature(
            "studio_metrics",
            "Studio metrics",
            "Get click-through rate, watch time, new subscribers and the retention curve per "
            "video, the channel's daily figures and each video's format, via Google.",
        ),
        Feature(
            "money",
            "Money",
            "Estimate revenue, show Partner Program progress, and read real revenue if you "
            "allow it.",
        ),
        Feature(
            "traffic_sources",
            "Traffic sources",
            "See where views come from (search, suggested videos, Shorts feed...) per video "
            "and per channel, via Google.",
        ),
        Feature(
            "comments_to_answer",
            "Comments to answer",
            "List the comments you have not replied to yet, with questions first.",
        ),
        Feature(
            "unread_emails",
            "Unread emails",
            "Count the unread emails sent to the channel's email address.",
        ),
        Feature(
            "discord_summary",
            "Discord summary",
            "Include this channel in the morning summary sent to Discord.",
        ),
        Feature(
            "search_terms",
            "Search terms",
            "See the YouTube searches that bring viewers to each video and to the channel, "
            "via Google.",
        ),
        Feature(
            "insights_reach", "Insights: how often shown", "Compare how often thumbnails appear."
        ),
        Feature(
            "insights_clicks", "Insights: what gets clicked", "Compare how often people click."
        ),
        Feature("insights_watch", "Insights: what gets watched", "Compare how much people watch."),
        Feature("insights_best", "Insights: best videos", "Show what the strongest videos share."),
        Feature(
            "release_calendar",
            "Release calendar",
            "Show this channel's releases on the calendar, with its scheduled YouTube videos "
            "via Google.",
        ),
        Feature(
            "change_log",
            "Title and thumbnail changes",
            "Note each change of a video's title or thumbnail, with the click-through rate "
            "before and after.",
        ),
    )
}

# What still means something without YouTube; every other feature works on its data alone.
ANY_NETWORK = {
    "video_stats",
    "stats_history",
    "unread_emails",
    "discord_summary",
    "release_calendar",
}


def enabled_for(conn: Connection, channel_id: int) -> dict[str, bool]:
    """Every feature of the registry with its state for one channel."""
    return enabled_for_many(conn, [channel_id])[channel_id]


def enabled_for_many(conn: Connection, channel_ids: list[int]) -> dict[int, dict[str, bool]]:
    """Feature states of several channels in one query."""
    states = {channel_id: dict.fromkeys(REGISTRY, True) for channel_id in channel_ids}
    marks = ",".join(["%s"] * len(channel_ids)) or "NULL"
    for row in conn.execute(
        f"SELECT channel_id, feature, enabled FROM channel_features "
        f"WHERE user_id = viewflare_user_id() AND channel_id IN ({marks})",
        channel_ids,
    ):
        if row["feature"] in REGISTRY:  # a key dropped from the registry is ignored
            states[row["channel_id"]][row["feature"]] = bool(row["enabled"])
    return states


def is_enabled(conn: Connection, channel_id: int, key: str) -> bool:
    return enabled_for(conn, channel_id)[REGISTRY[key].key]


def disabled_channels(conn: Connection, key: str) -> set[int]:
    """IDs of the channels where a feature is switched off."""
    if key not in REGISTRY:  # an unknown key is a bug: fail loudly
        raise KeyError(key)
    return {
        row["channel_id"]
        for row in conn.execute(
            "SELECT channel_id FROM channel_features "
            "WHERE user_id = viewflare_user_id() AND feature = %s AND NOT enabled",
            (key,),
        )
    }


def set_enabled(conn: Connection, channel_id: int, changes: dict[str, bool]) -> None:
    """Switch features on or off for a channel. Runs in the caller's transaction."""
    unknown = sorted(set(changes) - set(REGISTRY))
    if unknown:
        raise KeyError(unknown[0])
    conn.executemany(
        "INSERT INTO channel_features (channel_id, feature, enabled) VALUES (%s, %s, %s) "
        "ON CONFLICT (channel_id, feature) DO UPDATE SET enabled = excluded.enabled",
        [(channel_id, key, bool(value)) for key, value in changes.items()],
    )
