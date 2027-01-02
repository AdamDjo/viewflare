"""The first update requested by an explicit Google connection."""

from datetime import datetime, timedelta

from viewflare.analytics import money, studio
from viewflare.content import schedule, videos
from viewflare.core import limits, switch
from viewflare.core.config import Settings
from viewflare.core.db import Connection, Row

RETRY = timedelta(minutes=5)


def due_account(conn: Connection, now: datetime) -> Row | None:
    return conn.execute(
        "SELECT g.account_id, g.first_sync_at <= %s AS first, g.revenue_sync_at <= %s AS revenue "
        "FROM google_connections g JOIN accounts a ON a.id = g.account_id "
        "JOIN channels c ON c.id = a.channel_id "
        "WHERE g.user_id = viewflare_user_id() AND NOT g.needs_reconnect "
        "AND a.archived_at IS NULL AND c.archived_at IS NULL "
        "AND (g.first_sync_at <= %s OR g.revenue_sync_at <= %s) "
        "ORDER BY least(g.first_sync_at, g.revenue_sync_at), g.account_id LIMIT 1",
        (now, now, now, now),
    ).fetchone()


def run(conn: Connection, settings: Settings, api_key: str, now: datetime, row: Row) -> None:
    """Sync one account per turn under the worker's user lock. A cut turn stays due."""
    account_id = row["account_id"]
    where = " WHERE user_id = viewflare_user_id() AND account_id = %s"
    if row["first"]:
        retry_at = now + RETRY
        errors = []
        if api_key:
            public = videos.refresh_youtube_videos(conn, api_key, account_id=account_id)
            errors.extend(public.errors)
            if public.paused:
                retry_at = limits.next_reset(now)
                errors.append("Today's YouTube request limit was reached.")
        errors.extend(studio.sync_all(conn, settings, account_id=account_id))
        errors.extend(schedule.sync_all(conn, settings, account_id=account_id))
        conn.execute(
            "UPDATE google_connections SET first_sync_at = %s, first_sync_error = %s" + where,
            (retry_at if errors else None, errors[0] if errors else None, account_id),
        )
    if row["revenue"]:
        errors = money.sync_all(conn, settings, force=True, account_id=account_id)
        conn.execute(
            "UPDATE google_connections SET revenue_sync_at = %s" + where,
            (now + RETRY if errors else None, account_id),
        )


def enabled(conn: Connection, settings: Settings | None) -> bool:
    return bool(settings and settings.google_configured and switch.network_on(conn, "youtube"))
