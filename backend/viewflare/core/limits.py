"""What one person may use of the server: YouTube channels, YouTube units a day, and how often
they may press Refresh.

The owner sets a default for guests and, when needed, other values for one person. The owner has
no limit of their own, so an app without accounts has none; the server's daily budget applies to
everybody.

Fairness, in one sentence: once two thirds of the day's budget are spent, Refresh and whoever has
already used more than an equal share of the budget wait for the next day, and each round serves
first whoever has used least.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from viewflare.core.db import SYSTEM, Connection, act_for, lock, transaction

# The YouTube Data API gives each project 10,000 units a day, reset at midnight Pacific time.
DAILY_QUOTA = 10_000
# Updates stop here, leaving a margin for adding channels the same day.
REFRESH_BUDGET = 9_000
QUOTA_TIMEZONE = ZoneInfo("America/Los_Angeles")
# The day is tight from here: what is left is for the hourly updates of those who used little.
TIGHT = REFRESH_BUDGET * 2 // 3

# What a guest gets until the owner says otherwise. A followed channel costs 40 to 100 units a
# day (see tests/quota_day.py), so five of them fit.
DEFAULT_CHANNELS = 5
DEFAULT_UNITS = 500
REFRESH_EVERY = timedelta(minutes=15)
# The row of `job_runs` that says when the Refresh button was last used.
REFRESH_JOB = "refresh"

_SETTINGS = {"channels": "guest_channels", "units": "guest_units"}
OUT_OF_REQUESTS = "You've reached today's limit for YouTube requests."


class Reached(Exception):
    """A limit is reached. The message is safe to show to anyone; `until` is when it lifts, for
    the page to say in the person's own time zone."""

    def __init__(self, message: str, until: datetime | None = None, status: int = 429) -> None:
        super().__init__(message)
        self.message, self.status = message, status
        self.until = None if until is None else iso(until)


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- The quota day ---------------------------------------------------------------------------


def quota_day(now: datetime | None = None) -> str:
    """The YouTube quota day, as YYYY-MM-DD in Pacific time."""
    return (now or datetime.now(UTC)).astimezone(QUOTA_TIMEZONE).date().isoformat()


def next_reset(now: datetime | None = None) -> datetime:
    """The next midnight in California, when the quota starts again, in UTC."""
    today = (now or datetime.now(UTC)).astimezone(QUOTA_TIMEZONE).date()
    midnight = datetime.combine(today + timedelta(days=1), time(), tzinfo=QUOTA_TIMEZONE)
    return midnight.astimezone(UTC)


def quota_used(conn: Connection, platform: str = "youtube") -> int:
    """What the server spent today, everybody together."""
    row = conn.execute(
        "SELECT units FROM api_usage WHERE platform = %s AND day = %s", (platform, quota_day())
    ).fetchone()
    return row["units"] if row else 0


def used_today(conn: Connection) -> int:
    """What the requests of this connection's user would have cost alone today."""
    row = conn.execute(
        "SELECT units FROM user_api_usage WHERE user_id = viewflare_user_id() "
        "AND platform = 'youtube' AND day = %s",
        (quota_day(),),
    ).fetchone()
    return row["units"] if row else 0


def used_by(conn: Connection, user_ids: list[int]) -> dict[int, int]:
    """`used_today` of several users, on a connection for no user, left as it was."""
    used = {}
    try:
        for user_id in user_ids:
            act_for(conn, user_id)
            used[user_id] = used_today(conn)
    finally:
        act_for(conn, SYSTEM)
    return used


# --- The limits ------------------------------------------------------------------------------


def defaults(conn: Connection) -> dict[str, int]:
    """What a guest gets: `channels` and `units` a day."""
    stored = {
        row["key"]: int(row["value"])
        for row in conn.execute(
            "SELECT key, value FROM server_settings WHERE key = ANY(%s)",
            (list(_SETTINGS.values()),),
        )
    }
    return {
        "channels": stored.get(_SETTINGS["channels"], DEFAULT_CHANNELS),
        "units": stored.get(_SETTINGS["units"], DEFAULT_UNITS),
    }


def set_defaults(conn: Connection, channels: int, units: int) -> None:
    """Change what guests get, as the owner (PostgreSQL refuses anyone else)."""
    with transaction(conn):
        for name, value in (("channels", channels), ("units", units)):
            conn.execute(
                "INSERT INTO server_settings (key, value, updated_at) VALUES (%s, %s, now()) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value, "
                "updated_at = excluded.updated_at",
                (_SETTINGS[name], str(value)),
            )


def set_personal(conn: Connection, user_id: int, channels: int | None, units: int | None) -> bool:
    """Give one guest their own limits; None goes back to the default. False for anyone who is
    not a current guest. Only the owner's routes call it."""
    with transaction(conn):
        return bool(
            conn.execute(
                "UPDATE users SET max_channels = %s, daily_units = %s "
                "WHERE id = %s AND is_active AND NOT is_superuser",
                (channels, units, user_id),
            ).rowcount
        )


def of_user(conn: Connection) -> dict[str, int] | None:
    """The limits of this connection's user; None for the owner, who has none."""
    row = conn.execute(
        "SELECT is_superuser, max_channels, daily_units FROM users WHERE id = viewflare_user_id()"
    ).fetchone()
    if row is None or row["is_superuser"]:
        return None
    given = {"channels": row["max_channels"], "units": row["daily_units"]}
    return {name: value if given[name] is None else given[name] for name, value in
            defaults(conn).items()}  # fmt: skip


def own_left(conn: Connection) -> int | None:
    """The units left of this user's own day; None when they have no limit."""
    mine = of_user(conn)
    return None if mine is None else max(0, mine["units"] - used_today(conn))


def left(conn: Connection) -> int | None:
    """The units this user's updates may still ask for today; None when only the server's
    budget holds them (the owner).

    Their own limit, what the server has left, and on a tight day what is left of an equal
    share of the budget.
    """
    mine = own_left(conn)
    if mine is None:
        return None
    spent = quota_used(conn)
    room = min(mine, REFRESH_BUDGET - spent)
    if spent >= TIGHT:
        people = conn.execute("SELECT count(*) FROM users WHERE is_active").fetchone()[0]
        room = min(room, REFRESH_BUDGET // max(1, people) - used_today(conn))
    return max(0, room)


def paused(conn: Connection) -> bool:
    """Whether nothing may be asked from YouTube for this user until the quota day ends."""
    return left(conn) == 0


def hidden(conn: Connection, error: str) -> bool:
    """Whether an error is only the day's quota running out, which a guest is not told about:
    it is not a fault of their update."""
    return "quota" in error.lower() and of_user(conn) is not None


def take_one(conn: Connection) -> bool:
    """Count one unit against this user before a call they ask for, unless it would pass their
    limit. One statement, so that requests sent at once cannot pass it."""
    mine = of_user(conn)
    if mine is not None and mine["units"] < 1:
        return False
    with transaction(conn):
        counted = conn.execute(
            "INSERT INTO user_api_usage (platform, day, units) VALUES ('youtube', %s, 1) "
            "ON CONFLICT (user_id, platform, day) DO UPDATE SET units = user_api_usage.units + 1 "
            "WHERE %s::integer IS NULL OR user_api_usage.units < %s",
            (quota_day(), *[None if mine is None else mine["units"]] * 2),
        )
        return bool(counted.rowcount)


# --- Channels --------------------------------------------------------------------------------


def youtube_channels(conn: Connection) -> int:
    """The YouTube accounts whose videos are read: not archived, on a channel that is not."""
    return conn.execute(
        "SELECT count(*) FROM accounts JOIN channels ON channels.id = accounts.channel_id "
        "WHERE accounts.user_id = viewflare_user_id() AND accounts.platform = 'youtube' "
        "AND accounts.archived_at IS NULL AND channels.archived_at IS NULL"
    ).fetchone()[0]


def _no_channel_left(limit: int) -> Reached:
    plural = "" if limit == 1 else "s"
    return Reached(f"You've reached your limit of {limit} YouTube channel{plural}.", status=409)


def require_channel_slot(conn: Connection) -> None:
    """Refuse early, before a call is spent, what `channel_slots` would refuse."""
    mine = of_user(conn)
    if mine is not None and youtube_channels(conn) >= mine["channels"]:
        raise _no_channel_left(mine["channels"])


@contextmanager
def channel_slots(conn: Connection) -> Iterator[None]:
    """A transaction that is rolled back if it leaves the user with more YouTube channels than
    before and than their limit.

    The changes of one user run one at a time, so two requests cannot both take the last place.
    Somebody already over a lowered limit keeps what they have and can change it.
    """
    with transaction(conn):
        lock(conn, f"viewflare.channels.{conn.user_id}")
        before = youtube_channels(conn)
        yield
        mine = of_user(conn)
        if mine is not None and youtube_channels(conn) > max(before, mine["channels"]):
            raise _no_channel_left(mine["channels"])


# --- The Refresh button ----------------------------------------------------------------------


def refresh_again_at(conn: Connection, now: datetime | None = None) -> datetime | None:
    """When this user may press Refresh again; None when they may now."""
    if of_user(conn) is None:
        return None
    now = now or datetime.now(UTC)
    waits = []
    row = conn.execute(
        "SELECT started_at FROM job_runs WHERE user_id = viewflare_user_id() AND job = %s",
        (REFRESH_JOB,),
    ).fetchone()
    if row is not None:
        last = datetime.fromisoformat(row["started_at"])
        # A date in the future means the clock was moved back: do not wait for it.
        if now - REFRESH_EVERY < last <= now:
            waits.append(last + REFRESH_EVERY)
    if paused(conn) or quota_used(conn) >= TIGHT:
        waits.append(next_reset(now))
    return max(waits, default=None)


def claim_refresh(conn: Connection, now: datetime | None = None) -> None:
    """Take this user's turn at the Refresh button, or say when the next one is.

    The turn is stored, so that neither a restart nor another process gives it twice.
    """
    if of_user(conn) is None:
        return
    now = (now or datetime.now(UTC)).replace(microsecond=0)
    with transaction(conn):
        lock(conn, f"viewflare.refresh.{conn.user_id}")
        again = refresh_again_at(conn, now)
        if again is not None:
            raise Reached("Refresh isn't available yet.", again)
        conn.execute(
            "INSERT INTO job_runs (job, started_at, finished_at, ok) VALUES (%s, %s, %s, true) "
            "ON CONFLICT (user_id, job) DO UPDATE SET started_at = excluded.started_at, "
            "finished_at = excluded.finished_at",
            (REFRESH_JOB, now, now),
        )
