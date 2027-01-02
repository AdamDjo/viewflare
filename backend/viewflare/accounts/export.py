"""Everything a person has in ViewFlare, in one file they can read.

The file is built from the lists below, never from "all columns": a token, a key, a hash or a
setting of the server cannot slip in. A test fails when a new table or column is in neither a
list of what is exported nor a list of what is left out.

Rows are read a batch at a time and written to disk, so a long history is never held in memory.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import zipfile
from datetime import UTC, datetime, timedelta
from typing import IO, Any

from viewflare.core.db import Connection, snapshot, transaction

JOB = "export"
EVERY = timedelta(minutes=1)
# Above this, the file is zipped.
ZIP_ABOVE_BYTES = 5 * 1024 * 1024
NAME = "viewflare-export"
BATCH = 1000


def _columns(names: str) -> tuple[str, ...]:
    return tuple(names.split())


# Table -> its columns in the file. `name:expression` writes a column in a readable form.
EXPORTED: dict[str, tuple[str, ...]] = {
    "users": _columns("email name is_superuser is_active created_at news_opt_in news_choice_at"),
    "oauth_accounts": _columns("oauth_name account_email"),
    "sessions": _columns("created_at"),
    "invitations": _columns("created_at expires_at used_at revoked_at"),
    "app_settings": _columns("key value updated_at"),
    "channels": _columns(
        "id name email_alias description avatar_url banner_url emails_unread emails_checked_at "
        "off_at archived_at created_at"
    ),
    "accounts": _columns(
        "id channel_id platform platform_id handle url subscribers videos_synced_at videos_error "
        "videos_listed_at comments_synced_at comments_error comments_stopped archived_at created_at"
    ),
    "channel_features": _columns("channel_id feature enabled"),
    "channel_rpm": _columns("channel_id format low high currency"),
    "videos": _columns(
        "id account_id platform_id title published_at thumbnail_url duration_seconds format "
        "media_type views likes comments reach shares saves avg_watch_seconds insights_at "
        "views_24h rising score score_peers score_low score_high synced_at removed_at "
        "comments_read comments_read_at"
    ),
    "video_snapshots": (
        "video_id",
        "taken_at:to_timestamp(taken_at)",
        *_columns("views likes comments reach shares saves avg_watch_seconds"),
    ),
    "video_changes": _columns("id video_id field old_value new_value detected_at seen_before_at"),
    "video_studio_stats": _columns(
        "video_id ctr impressions avg_view_seconds avg_view_percentage subscribers_gained "
        "updated_at"
    ),
    "scheduled_videos": _columns(
        "account_id platform_id title publish_at thumbnail_url duration_seconds"
    ),
    "schedule_syncs": _columns("account_id uploads_id synced_at error"),
    "job_runs": _columns("job started_at finished_at ok message"),
    "update_turns": _columns("problem next_run_at changed_at figures_erased_by"),
    "user_api_usage": _columns("platform day units"),
    "comments_to_answer": _columns(
        "account_id comment_id video_platform_id author text published_at likes is_question"
    ),
    "google_connections": _columns(
        "account_id scope connected_at needs_reconnect withdrawn_at studio_synced_at studio_error "
        "first_sync_error reporting_error"
    ),
    "instagram_connections": _columns("account_id connected_at needs_reconnect synced_at error"),
    "tiktok_connections": _columns("account_id scope connected_at needs_reconnect synced_at error"),
    "video_reach_days": _columns("account_id video_platform_id day impressions clicks"),
    "video_reach_source_days": _columns(
        "account_id day video_platform_id source impressions clicks"
    ),
    "reach_source_jobs": _columns("account_id error"),
    "revenue_access": _columns("account_id"),
    "revenue_days": _columns("account_id day format revenue currency"),
    "money_syncs": _columns(
        "account_id tried_at revenue_error refused watch_minutes short_views watch_error"
    ),
    "traffic_syncs": _columns("account_id synced_at error"),
    "traffic_fetches": _columns("account_id video_platform_id fetched_at"),
    "traffic_views": _columns("account_id video_platform_id source views"),
    "retention_syncs": _columns("account_id synced_at error"),
    "retention_curves": _columns("account_id video_platform_id fetched_at points"),
    "search_term_syncs": _columns("account_id synced_at error"),
    "search_term_fetches": _columns("account_id video_platform_id fetched_at"),
    "search_terms": _columns("account_id video_platform_id term views"),
    "channel_analytics_syncs": _columns("account_id synced_at error"),
    "channel_analytics_days": _columns(
        "account_id day format views engaged_views watch_minutes avg_view_percentage "
        "subscribers_gained subscribers_lost shares"
    ),
    "launch_history_days": (
        "video_id",
        "account_id",
        "published:to_timestamp(published)",
        "release_day_views",
        "next_day_views",
    ),
    "launch_history_syncs": _columns("account_id synced_at error"),
}

# Whose rows a table holds, when not by `user_id`, and which rows are left out.
_OWN = {"users": "id = viewflare_user_id()", "invitations": "created_by = viewflare_user_id()"}
_ONLY = {
    # The Discord webhook is a secret address: only the time of the message leaves.
    "app_settings": "key = 'discord_time' AND NOT secret",
}

# Left out of an exported table: secrets, hashes and ViewFlare's own bookkeeping.
LEFT_OUT: dict[str, frozenset[str]] = {
    table: frozenset(names.split())
    for table, names in {
        "users": "id hashed_password is_verified removed_at max_channels daily_units",
        "oauth_accounts": "id user_id account_id access_token refresh_token expires_at",
        "sessions": "token user_id",
        "invitations": "id token_hash created_by used_by",
        "app_settings": "user_id secret",
        "google_connections": "user_id refresh_token access_token access_expires_at "
        "reporting_job_id reach_after first_sync_at revenue_sync_at reporting_again_at",
        "update_turns": "user_id",
        "instagram_connections": "user_id access_token",
        "tiktok_connections": "user_id open_id access_token refresh_token access_expires_at "
        "refresh_expires_at",
        "reach_source_jobs": "user_id job_id reach_after",
    }.items()
}
# Every other exported table leaves out only whose row it is.
ALWAYS_LEFT_OUT = frozenset({"user_id"})
# Tables with nothing of the person's to give.
LEFT_OUT_TABLES = frozenset(
    {
        "schema_migrations",
        "api_usage",
        "reporting_usage",
        "server_settings",  # the server's clients, keys and mailbox
        "sign_in_states",  # sign-ins in progress: secrets that live ten minutes
        "sign_in_attempts",
        "google_oauth_states",
        "tiktok_oauth_states",
        "pending_revocations",  # tokens still to revoke, tied to no one
        "erasure_log",
        "worker_state",  # when the worker was last seen and how its round went: it names no one
    }
)


def claim(conn: Connection, now: datetime | None = None) -> bool:
    """Whether an export may start now: one per person per minute."""
    now = (now or datetime.now(UTC)).replace(microsecond=0)
    with transaction(conn):
        return bool(
            conn.execute(
                "INSERT INTO job_runs (job, started_at, finished_at, ok) "
                "VALUES (%s, %s, %s, true) ON CONFLICT (user_id, job) DO UPDATE SET "
                "started_at = excluded.started_at, finished_at = excluded.finished_at "
                "WHERE job_runs.started_at <= %s",
                (JOB, now, now, now - EVERY),
            ).rowcount
        )


def build(conn: Connection) -> tuple[IO[bytes], str, str]:
    """The file, ready to read from its start, with its name and type. The caller closes it."""
    # Closed by the caller: it outlives this function.
    plain = tempfile.SpooledTemporaryFile(max_size=ZIP_ABOVE_BYTES)  # noqa: SIM115
    try:
        _write(conn, plain)
        size = plain.tell()
        plain.seek(0)
        if size <= ZIP_ABOVE_BYTES:
            return plain, f"{NAME}.json", "application/json"
        zipped = tempfile.SpooledTemporaryFile(max_size=ZIP_ABOVE_BYTES)  # noqa: SIM115
        with (
            zipfile.ZipFile(zipped, "w", zipfile.ZIP_DEFLATED) as archive,
            archive.open(f"{NAME}.json", "w", force_zip64=True) as entry,
        ):
            shutil.copyfileobj(plain, entry)
        plain.close()
        zipped.seek(0)
        return zipped, f"{NAME}.zip", "application/zip"
    except BaseException:
        plain.close()
        raise


def _write(conn: Connection, out: IO[bytes]) -> None:
    """One JSON object, a row per line, all tables as they were at the same moment."""

    def put(text: str) -> None:
        out.write(text.encode("utf-8", "replace"))

    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    put(f'{{\n"exported_at": "{now}",\n"tables": {{')
    with snapshot(conn):
        for position, table in enumerate(EXPORTED):
            put(f'{"," if position else ""}\n"{table}": [')
            with conn.cursor(name="export") as cursor:
                cursor.itersize = BATCH
                cursor.execute(_query(table))
                for number, row in enumerate(cursor):
                    put(("," if number else "") + "\n" + _line(table, row))
            put("\n]")
    put("\n}\n}\n")


def _query(table: str) -> str:
    """Only the names of the lists above ever reach the query."""
    selected = []
    for column in EXPORTED[table]:
        name, _, expression = column.partition(":")
        selected.append(f"{expression} AS {name}" if expression else name)
    where = _OWN.get(table, "user_id = viewflare_user_id()")
    if table in _ONLY:
        where += f" AND {_ONLY[table]}"
    return f"SELECT {', '.join(selected)} FROM {table} WHERE {where}"


def _line(table: str, row: Any) -> str:
    values = dict(row)
    if table == "retention_curves" and values["points"] is not None:
        values["points"] = json.loads(values["points"])
    return json.dumps(values, ensure_ascii=False, default=str)
