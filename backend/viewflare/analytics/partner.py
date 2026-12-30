"""Progress toward the YouTube Partner Program, from the official thresholds.

The thresholds are kept here only. Google's figures of qualified watch hours and Shorts views
are not in any API, so these are ViewFlare's estimate: YouTube Studio decides.
"""

from __future__ import annotations

import math
from datetime import date, timedelta

from viewflare.core.db import Connection

# Checked on 2026-12-24.
SOURCES = {
    "early": "https://support.google.com/youtube/answer/13429240",
    "full": "https://support.google.com/youtube/answer/72851",
    # New entry thresholds for ad revenue from 1 February 2027; the earlier tier keeps its own.
    "change": "https://support.google.com/youtube/answer/12843009",
}
CHECKED = "2026-12-24"
FULL_CHANGES_ON = date(2027, 2, 1)

UPLOAD_DAYS = 90
HOURS_DAYS = 365
SHORTS_DAYS = 90

EARLY = {"subscribers": 500, "uploads": 3, "hours": 3_000, "shorts": 3_000_000}
FULL = {"subscribers": 1_000, "hours": 4_000, "shorts": 10_000_000}
FULL_NEXT = {"subscribers": 1_000, "hours": 8_000, "shorts": 20_000_000}

# A date needs this much recent history and real growth, and is never further than this.
GROWTH_DAYS = 90
MIN_GAINED = 10  # net subscribers over GROWTH_DAYS
MAX_DAYS_AHEAD = 365


def full_thresholds(day: date) -> dict:
    return FULL_NEXT if day >= FULL_CHANGES_ON else FULL


def _marks(values: list) -> str:
    return ", ".join(["%s"] * len(values))


def _figures(conn: Connection, accounts: list[int], today: date) -> dict:
    """What is known today. None where it is not."""
    marks = _marks(accounts)
    subscribers = [
        row[0]
        for row in conn.execute(
            "SELECT subscribers FROM accounts WHERE user_id = viewflare_user_id() "
            f"AND id IN ({marks})",
            accounts,
        )
    ]
    since = (today - timedelta(days=UPLOAD_DAYS)).isoformat()
    uploads = conn.execute(
        f"SELECT COUNT(*) FROM videos WHERE account_id IN ({marks}) "
        "AND removed_at IS NULL AND published_at >= %s",
        [*accounts, since],
    ).fetchone()[0]
    watched = conn.execute(
        "SELECT watch_minutes, short_views FROM money_syncs "
        f"WHERE account_id IN ({marks}) AND watch_minutes IS NOT NULL",
        accounts,
    ).fetchall()
    complete = len(watched) == len(accounts)
    return {
        "subscribers": None if None in subscribers else sum(subscribers),
        "uploads": uploads,
        "hours": sum(row[0] for row in watched) / 60 if complete else None,
        "shorts": sum(row[1] for row in watched) if complete else None,
    }


def _rates(conn: Connection, accounts: list[int], end: date) -> dict | None:
    """Net subscribers and long-video hours per day over the last GROWTH_DAYS days Google
    knows about. None while the history is shorter than that."""
    marks = _marks(accounts)
    start = (end - timedelta(days=GROWTH_DAYS - 1)).isoformat()
    firsts = conn.execute(
        "SELECT MIN(day) FROM channel_analytics_days "
        f"WHERE account_id IN ({marks}) GROUP BY account_id",
        accounts,
    ).fetchall()
    if len(firsts) != len(accounts) or max(row[0] for row in firsts) > start:
        return None
    row = conn.execute(
        "SELECT SUM(subscribers_gained) - SUM(subscribers_lost), "
        "SUM(CASE WHEN format = 'video' THEN watch_minutes END) FROM channel_analytics_days "
        f"WHERE account_id IN ({marks}) AND day BETWEEN %s AND %s",
        [*accounts, start, end.isoformat()],
    ).fetchone()
    gained = row[0]
    if gained is None or gained < MIN_GAINED:
        return None
    return {"subscribers": gained / GROWTH_DAYS, "hours": (row[1] or 0) / 60 / GROWTH_DAYS}


def _days_to(have: dict, goals: dict, rates: dict) -> int | None:
    """Days until the subscribers and the watch hours are both there, at the recent pace.

    Watch hours count over a rolling year, so old days leave as new ones arrive. Shorts views
    count over 90 days: a steady pace never raises them, so they give no date.
    """
    days = 0
    for key in ("subscribers", "hours"):
        missing = goals[key] - have[key]
        if missing <= 0:
            continue
        rate = rates[key]
        if key == "hours":
            rate -= have[key] / HOURS_DAYS
        if rate <= 0:
            return None
        days = max(days, math.ceil(missing / rate))
    return days if 0 < days <= MAX_DAYS_AHEAD else None


def _reached(have: dict, goals: dict) -> bool:
    def met(key: str) -> bool:
        return have[key] is not None and have[key] >= goals[key]

    return (
        met("subscribers")
        and ("uploads" not in goals or met("uploads"))
        and (met("hours") or met("shorts"))
    )


def _date(have: dict, key: str, rates: dict | None, today: date) -> str | None:
    if rates is None or have["subscribers"] is None or have["hours"] is None:
        return None
    if key == "early":
        if have["uploads"] < EARLY["uploads"]:
            return None  # posting is the user's choice: not something to forecast
        days = _days_to(have, EARLY, rates)
    else:
        days = _days_to(have, full_thresholds(today), rates)
        # A date past the change is judged against the thresholds of that day.
        if days and today + timedelta(days=days) >= FULL_CHANGES_ON:
            days = _days_to(have, FULL_NEXT, rates)
    return (today + timedelta(days=days)).isoformat() if days else None


def progress(
    conn: Connection,
    accounts: list[int],
    today: date,
    through: date | None,
    *,
    forecast: bool,
) -> dict:
    """The two tiers of one channel. `forecast` is False for a channel that is off."""
    have = _figures(conn, accounts, today)
    rates = _rates(conn, accounts, through) if forecast and through else None
    tiers = []
    for key, goals in (("early", EARLY), ("full", full_thresholds(today))):
        reached = _reached(have, goals)
        tiers.append(
            {
                "key": key,
                "goals": {name: {"value": have[name], "target": t} for name, t in goals.items()},
                "reached": reached,
                "date": None if reached else _date(have, key, rates, today),
                "source": SOURCES[key],
            }
        )
    change = None
    if today < FULL_CHANGES_ON:
        change = {
            "on": FULL_CHANGES_ON.isoformat(),
            "hours": FULL_NEXT["hours"],
            "shorts": FULL_NEXT["shorts"],
            "source": SOURCES["change"],
        }
    return {"tiers": tiers, "change": change}
