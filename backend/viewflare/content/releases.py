"""The release calendar: what every channel has published or scheduled between two moments.

Reads the database only. Scheduled videos come from their own table (see `schedule.py`).

Two releases are close when two different channels release on the same network within
`CLOSE_WINDOW` of each other. It states that fact only. Channels that are off are compared
with nothing.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from viewflare.core import features, switch
from viewflare.core.db import Connection

CLOSE_WINDOW = timedelta(hours=3)
# A video past its time but not yet seen as published stays "scheduled" this long: the next
# refresh settles it.
OVERDUE = timedelta(hours=6)
NETWORKS = ("youtube", "instagram", "tiktok")

_ACCOUNTS = (
    "JOIN channels ON channels.id = accounts.channel_id "
    "WHERE accounts.user_id = viewflare_user_id() AND accounts.archived_at IS NULL "
    "AND channels.archived_at IS NULL"
)


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _releases(conn: Connection, start: str, end: str, now: datetime) -> list[dict]:
    """Every release of the range, of the channels and networks on the calendar."""
    published = conn.execute(
        "SELECT videos.id, accounts.channel_id, channels.name AS channel_name, "
        "accounts.platform AS network, videos.title, videos.published_at AS at, "
        "videos.thumbnail_url, videos.duration_seconds, videos.views, false AS scheduled "
        "FROM videos JOIN accounts ON accounts.id = videos.account_id "
        f"{_ACCOUNTS} AND videos.removed_at IS NULL "
        "AND videos.published_at >= %s AND videos.published_at < %s ORDER BY videos.id",
        (start, end),
    ).fetchall()
    scheduled = conn.execute(
        "SELECT NULL AS id, accounts.channel_id, channels.name AS channel_name, "
        "accounts.platform AS network, s.title, s.publish_at AS at, s.thumbnail_url, "
        "s.duration_seconds, NULL AS views, true AS scheduled "
        "FROM scheduled_videos s JOIN accounts ON accounts.id = s.account_id "
        f"{_ACCOUNTS} AND s.publish_at >= %s AND s.publish_at < %s AND s.publish_at >= %s "
        # Once out, the video is in the list of published ones: never both.
        "AND NOT EXISTS (SELECT 1 FROM videos WHERE videos.account_id = s.account_id "
        "AND videos.platform_id = s.platform_id AND videos.removed_at IS NULL) "
        "ORDER BY s.account_id, s.platform_id",
        (start, end, _iso(now - OVERDUE)),
    ).fetchall()
    off_networks = switch.off_networks(conn)
    off_calendar = features.disabled_channels(conn, "release_calendar")
    found = [
        dict(row) | {"scheduled": bool(row["scheduled"])}
        for row in (*published, *scheduled)
        if row["network"] not in off_networks and row["channel_id"] not in off_calendar
    ]
    return sorted(found, key=lambda r: (r["at"], r["channel_name"]))


def _mark_close(releases: list[dict], off: set[int]) -> None:
    """Name, on each release, the other channels releasing close to it on the same network."""
    moments = [datetime.fromisoformat(release["at"]) for release in releases]
    for index, release in enumerate(releases):
        names: set[str] = set()
        if release["channel_id"] not in off:
            for step in (-1, 1):
                other = index + step
                while 0 <= other < len(releases):
                    if abs(moments[other] - moments[index]) > CLOSE_WINDOW:
                        break
                    near = releases[other]
                    if (
                        near["network"] == release["network"]
                        and near["channel_id"] != release["channel_id"]
                        and near["channel_id"] not in off
                    ):
                        names.add(near["channel_name"])
                    other += step
        release["close_to"] = sorted(names)


def _sources(conn: Connection, channel_id: int | None, network: str | None) -> dict:
    """What the calendar may be missing for the chosen channels and network: channels whose
    scheduled videos need Google, and channels whose last refresh failed."""
    off_networks = switch.off_networks(conn)
    off_calendar = features.disabled_channels(conn, "release_calendar")
    not_connected: set[str] = set()
    failed: set[str] = set()
    networks: set[str] = set()
    for row in conn.execute(
        "SELECT accounts.channel_id, channels.name, accounts.platform, accounts.videos_error, "
        "g.account_id AS google, g.needs_reconnect, s.error AS schedule_error, "
        "(SELECT error FROM instagram_connections i WHERE i.account_id = accounts.id) "
        "AS instagram_error, "
        "(SELECT error FROM tiktok_connections t WHERE t.account_id = accounts.id) "
        "AS tiktok_error "
        "FROM accounts LEFT JOIN google_connections g ON g.account_id = accounts.id "
        "LEFT JOIN schedule_syncs s ON s.account_id = accounts.id "
        f"{_ACCOUNTS} AND accounts.platform_id IS NOT NULL ORDER BY channels.name, accounts.id"
    ):
        if (
            row["platform"] in off_networks
            or row["channel_id"] in off_calendar
            or channel_id not in (None, row["channel_id"])
            or network not in (None, row["platform"])
        ):
            continue
        networks.add(row["platform"])
        if row["platform"] == "youtube":
            connected = row["google"] is not None and not row["needs_reconnect"]
            if not connected:
                not_connected.add(row["name"])
            if row["videos_error"] or (connected and row["schedule_error"]):
                failed.add(row["name"])
        elif row[f"{row['platform']}_error"]:
            failed.add(row["name"])
    return {
        "networks": [n for n in NETWORKS if n in networks],
        "not_connected": sorted(not_connected),
        "failed": sorted(failed),
    }


def build(
    conn: Connection,
    start: datetime,
    end: datetime,
    channel_id: int | None = None,
    network: str | None = None,
    now: datetime | None = None,
) -> dict:
    """The releases from `start` up to `end`, oldest first.

    The filters choose what is listed; closeness is judged against every channel, so one
    channel's calendar still says which others release at the same time.
    """
    now = now or datetime.now(UTC)
    # A release just outside the range can be close to one inside it.
    releases = _releases(conn, _iso(start - CLOSE_WINDOW), _iso(end + CLOSE_WINDOW), now)
    _mark_close(releases, switch.off_channels(conn))
    first, last = _iso(start), _iso(end)
    return {
        "releases": [
            release
            for release in releases
            if first <= release["at"] < last
            and channel_id in (None, release["channel_id"])
            and network in (None, release["network"])
        ],
    } | _sources(conn, channel_id, network)
