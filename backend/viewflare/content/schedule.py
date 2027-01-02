"""Scheduled YouTube videos: read with the owner's Google sign-in, shown on the calendar only.

A scheduled video is a private video with a publishing time. The public key never sees one,
so it takes the read-only Google connection. Nothing here touches `videos`: no figure, verdict,
alert or summary can count a video that is not out. A private video without a publishing time
is read to know it has none, and never stored.

Cost per channel and refresh: one unit for the latest 50 uploads, one more when some of them
are private. Older pages are read only while a page still holds private videos.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from viewflare.analytics import studio
from viewflare.content import videos
from viewflare.core import features, limits, switch
from viewflare.core.config import Settings
from viewflare.core.db import Connection, lock, transaction
from viewflare.core.vault import Vault, VaultError
from viewflare.platforms import google, youtube

FEATURE = "release_calendar"
# 200 uploads: enough for a large batch of videos scheduled ahead.
MAX_PAGES = 4

log = logging.getLogger(__name__)


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _spend(conn: Connection) -> None:
    """Count one unit before the call it pays for, or stop when today's budget is spent."""
    if videos.quota_used(conn) + 1 > videos.REFRESH_BUDGET or limits.paused(conn):
        raise videos.QuotaExceeded("Today's YouTube quota is used up.")
    videos.record_usage(conn, 1)
    videos.charge(conn, 1)


def _publish_time(item: dict, now: datetime) -> str | None:
    """When a private video is due, or None when it is not scheduled."""
    status = item.get("status", {})
    if status.get("privacyStatus") != "private" or not status.get("publishAt"):
        return None
    due = datetime.fromisoformat(status["publishAt"])
    return _iso(due) if due > now else None


def _read(conn: Connection, token: str, account_id: int) -> tuple[str, list[tuple]]:
    """The uploads playlist and the scheduled videos of one account."""
    row = conn.execute(
        "SELECT uploads_id FROM schedule_syncs WHERE account_id = %s", (account_id,)
    ).fetchone()
    uploads = row["uploads_id"] if row else None
    if not uploads:
        _spend(conn)
        uploads = google.uploads_playlist(token)
        if not uploads:
            raise google.GoogleError("YouTube did not say where this channel's videos are.")

    private: list[str] = []
    page_token = None
    for _ in range(MAX_PAGES):
        _spend(conn)
        try:
            page = google.uploads_page(token, uploads, page_token)
        except google.GoogleError as exc:
            if exc.status == 404 and not page_token:  # no upload yet
                break
            raise
        found = [
            item["contentDetails"]["videoId"]
            for item in page.get("items") or []
            if item.get("status", {}).get("privacyStatus") == "private"
        ]
        private += found
        page_token = page.get("nextPageToken")
        if not found or not page_token:
            break

    # Those already known are asked again, however far down the list they are now.
    known = [
        r["platform_id"]
        for r in conn.execute(
            "SELECT platform_id FROM scheduled_videos WHERE account_id = %s", (account_id,)
        )
    ]
    ids = list(dict.fromkeys(private + known))
    now = datetime.now(UTC)
    scheduled = []
    for start in range(0, len(ids), youtube.PAGE_SIZE):
        _spend(conn)
        for item in google.own_videos(token, ids[start : start + youtube.PAGE_SIZE]):
            due = _publish_time(item, now)
            if due is None:
                continue
            snippet = item.get("snippet", {})
            scheduled.append(
                (
                    account_id,
                    item["id"],
                    snippet.get("title", ""),
                    due,
                    youtube.thumbnail(snippet),
                    youtube.parse_duration(item.get("contentDetails", {}).get("duration")),
                )
            )
    return uploads, scheduled


def sync_account(conn: Connection, settings: Settings, account_id: int) -> None:
    """Replace an account's scheduled videos with those YouTube has now."""
    vault = Vault(settings.secret_key)
    row = conn.execute(
        "SELECT * FROM google_connections WHERE account_id = %s", (account_id,)
    ).fetchone()
    if row is None:
        return
    token = studio._access_token(conn, settings, vault, row)
    uploads, scheduled = _read(conn, token, account_id)
    with transaction(conn):
        if not studio.still_connected(conn, account_id):
            return
        lock(conn, f"scheduled:{account_id}")
        conn.execute("DELETE FROM scheduled_videos WHERE account_id = %s", (account_id,))
        conn.executemany(
            "INSERT INTO scheduled_videos (account_id, platform_id, title, "
            "publish_at, thumbnail_url, duration_seconds) VALUES (%s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (account_id, platform_id) DO UPDATE SET title = excluded.title, "
            "publish_at = excluded.publish_at, thumbnail_url = excluded.thumbnail_url, "
            "duration_seconds = excluded.duration_seconds",
            scheduled,
        )
        conn.execute(
            "INSERT INTO schedule_syncs (account_id, uploads_id, synced_at) VALUES (%s, %s, %s) "
            "ON CONFLICT (account_id) DO UPDATE SET uploads_id = excluded.uploads_id, "
            "synced_at = excluded.synced_at, error = NULL",
            (account_id, uploads, _iso(datetime.now(UTC))),
        )


def sync_all(conn: Connection, settings: Settings, *, account_id: int | None = None) -> list[str]:
    """Read the scheduled videos of every connected account whose channel is on the calendar.

    Returns the error messages of the accounts that failed; they keep their last list.
    """
    if not switch.network_on(conn, "youtube") or not settings.google_configured:
        return []
    if limits.paused(conn):
        return []
    off = features.disabled_channels(conn, FEATURE)
    errors: list[str] = []
    for row in conn.execute(
        "SELECT accounts.id, accounts.channel_id FROM google_connections g "
        "JOIN accounts ON accounts.id = g.account_id "
        "JOIN channels ON channels.id = accounts.channel_id "
        "WHERE accounts.user_id = viewflare_user_id() AND accounts.archived_at IS NULL "
        "AND channels.archived_at IS NULL "
        "AND NOT g.needs_reconnect AND (%s::bigint IS NULL OR accounts.id = %s) "
        "ORDER BY accounts.id",
        (account_id, account_id),
    ).fetchall():
        if row["channel_id"] in off:
            continue
        try:
            sync_account(conn, settings, row["id"])
            continue
        except (google.GoogleError, VaultError, studio.StudioError, videos.QuotaExceeded) as exc:
            message = str(exc)
            if limits.hidden(conn, message):  # not an error: read again another day
                continue
            if isinstance(exc, google.GoogleError) and exc.needs_reconnect:
                with transaction(conn):
                    conn.execute(
                        "UPDATE google_connections SET needs_reconnect = true WHERE "
                        "account_id = %s",
                        (row["id"],),
                    )
                message = "Google no longer accepts this connection. Connect again."
        except Exception as exc:  # one account must never stop the others
            # The type only: the reply holds titles of videos that are not out.
            log.error("Scheduled videos sync failed (%s)", type(exc).__name__)
            message = f"Unexpected error ({type(exc).__name__}). See the ViewFlare logs."
        with transaction(conn):
            if not studio.still_connected(conn, row["id"]):
                continue
            conn.execute(
                "INSERT INTO schedule_syncs (account_id, error) VALUES (%s, %s) "
                "ON CONFLICT (account_id) DO UPDATE SET error = excluded.error",
                (row["id"], message),
            )
        errors.append(message)
    return errors
