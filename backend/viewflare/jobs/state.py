"""What the worker writes down about itself, and what the owner's status page reads of it.

Nothing here holds a figure, or the name of a channel: a problem is the name of a network.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from viewflare.accounts.erasure import GUEST_KEPT_FOR
from viewflare.channels.revocations import KEEP_FOR
from viewflare.core import erasures, limits
from viewflare.core.db import SYSTEM, Connection, act_for, transaction

# The worker says it is alive several times a minute: after this long it has stopped.
STALE_AFTER = timedelta(minutes=5)


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


# --- Written by the worker, on a connection for no user -----------------------------------


def beat(conn: Connection) -> None:
    conn.execute(
        "INSERT INTO worker_state (seen_at) VALUES (%s) "
        "ON CONFLICT (id) DO UPDATE SET seen_at = excluded.seen_at",
        (_now(),),
    )


def start_run(conn: Connection) -> None:
    conn.execute(
        "INSERT INTO worker_state (run_started_at) VALUES (%s) "
        "ON CONFLICT (id) DO UPDATE SET run_started_at = excluded.run_started_at, "
        "run_finished_at = NULL, run_result = NULL, run_updated = 0, run_failed = 0",
        (_now(),),
    )


def finish_run(conn: Connection, updated: int, failed: int) -> None:
    conn.execute(
        "UPDATE worker_state SET run_finished_at = %s, run_result = %s, run_updated = %s, "
        "run_failed = %s",
        (_now(), "failed" if failed else "ok", updated, failed),
    )


def mark_cut_run(conn: Connection) -> None:
    """Close a round left open by a worker that stopped in the middle of it. Only call it
    while holding the worker's lock: nobody else can be running one then."""
    conn.execute(
        "UPDATE worker_state SET run_result = 'interrupted' "
        "WHERE run_started_at IS NOT NULL AND run_result IS NULL"
    )


# --- Written by the worker, on the connection of a user -----------------------------------


def record_turn(
    conn: Connection,
    problem: str | None,
    next_run_at: datetime | None,
    figures_erased_by: str | None,
) -> None:
    """Keep what the status page tells of this user. Writes only what changed."""
    with transaction(conn):
        conn.execute(
            "INSERT INTO update_turns (problem, next_run_at, figures_erased_by, changed_at) "
            "VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (user_id) DO UPDATE SET problem = excluded.problem, "
            "next_run_at = excluded.next_run_at, "
            "figures_erased_by = excluded.figures_erased_by, "
            # Since when the problem lasts: the next run moving does not restart it.
            "changed_at = CASE WHEN update_turns.problem IS DISTINCT FROM excluded.problem "
            "THEN excluded.changed_at ELSE update_turns.changed_at END "
            "WHERE (update_turns.problem, update_turns.next_run_at, "
            "update_turns.figures_erased_by) IS DISTINCT FROM "
            "(excluded.problem, excluded.next_run_at, excluded.figures_erased_by)",
            (problem, next_run_at, figures_erased_by, _now()),
        )


# --- Read ---------------------------------------------------------------------------------


def seen_at(conn: Connection) -> str | None:
    row = conn.execute("SELECT seen_at FROM worker_state").fetchone()
    return row["seen_at"] if row else None


def is_alive(conn: Connection, now: datetime | None = None) -> bool:
    seen = seen_at(conn)
    return seen is not None and (now or _now()) - datetime.fromisoformat(seen) <= STALE_AFTER


def status(conn: Connection) -> dict:
    """The owner's status page, on a connection for no user. It stops acting for nobody
    only to read each user's own turn, and nothing else of theirs."""
    now = _now()
    run = conn.execute(
        "SELECT run_started_at, run_finished_at, run_result, run_updated, run_failed "
        "FROM worker_state WHERE run_started_at IS NOT NULL"
    ).fetchone()
    turns = _turns(conn)
    next_run = min((turn["next_run_at"] for turn in turns if turn["next_run_at"]), default=None)
    return {
        "alive": is_alive(conn, now),
        "seen_at": seen_at(conn),
        "run": None if run is None else _run(run),
        "next_run_at": None if next_run is None else max(next_run, _iso(now)),
        "problems": [
            {"who": turn["who"], "problem": turn["problem"], "since": turn["changed_at"]}
            for turn in turns
            if turn["problem"]
        ],
        "pending_erasures": _pending_erasures(conn, turns),
        "erasures": erasures.recent(conn),
    }


def usage(conn: Connection) -> dict:
    """Today's YouTube units, the server's and each person's, for the owner's status page. A
    call several people need is spent once and counted for each, so theirs can add up to more
    than the total."""
    people = []
    try:
        for user in _active_users(conn):
            act_for(conn, user["id"])
            mine = limits.of_user(conn)
            people.append(
                {
                    "who": _who(user),
                    "used": limits.used_today(conn),
                    "limit": None if mine is None else mine["units"],
                }
            )
    finally:
        act_for(conn, SYSTEM)
    return {
        "used": limits.quota_used(conn),
        "budget": limits.REFRESH_BUDGET,
        "resets_at": limits.iso(limits.next_reset()),
        "people": people,
    }


def _active_users(conn: Connection) -> list:
    """Every active user, the owner first."""
    return conn.execute(
        "SELECT id, name, email, is_superuser FROM users WHERE is_active "
        "ORDER BY is_superuser DESC, id"
    ).fetchall()


def _who(user) -> str:
    return "You" if user["is_superuser"] else (user["name"] or user["email"])


def _turns(conn: Connection) -> list[dict]:
    """The last turn of every active user, the owner first."""
    users = _active_users(conn)
    turns = []
    try:
        for user in users:
            act_for(conn, user["id"])
            row = conn.execute(
                "SELECT problem, next_run_at, figures_erased_by, changed_at FROM update_turns "
                "WHERE user_id = viewflare_user_id()"
            ).fetchone()
            if row is not None:
                turns.append(dict(row) | {"who": _who(user)})
    finally:
        act_for(conn, SYSTEM)
    return turns


def _run(row) -> dict:
    started, finished = row["run_started_at"], row["run_finished_at"]
    seconds = None
    if finished is not None:
        seconds = int(
            (datetime.fromisoformat(finished) - datetime.fromisoformat(started)).total_seconds()
        )
    return {
        "started_at": started,
        "seconds": seconds,
        "result": row["run_result"] or "running",
        "updated": row["run_updated"],
        "failed": row["run_failed"],
    }


def _pending_erasures(conn: Connection, turns: list[dict]) -> list[dict]:
    """What is still to be erased or revoked: how many, and by when at the latest."""
    waiting = (
        (
            "guest",
            GUEST_KEPT_FOR,
            "SELECT count(*) AS count, min(removed_at) AS since FROM users "
            "WHERE NOT is_active AND NOT is_superuser AND removed_at IS NOT NULL",
        ),
        (
            "sign_in",
            KEEP_FOR,
            "SELECT count(*) AS count, min(queued_at) AS since FROM pending_revocations",
        ),
    )
    pending = []
    for kind, delay, query in waiting:
        row = conn.execute(query).fetchone()
        if row["count"]:
            by = datetime.fromisoformat(row["since"]) + delay
            pending.append({"kind": kind, "count": row["count"], "by": _iso(by)})
    withdrawn = [turn["figures_erased_by"] for turn in turns if turn["figures_erased_by"]]
    if withdrawn:  # counted in people, whose access to YouTube was withdrawn
        pending.append({"kind": "figures", "count": len(withdrawn), "by": min(withdrawn)})
    return pending
