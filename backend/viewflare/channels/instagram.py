"""Instagram accounts: connect with a pasted token, then fetch posts and reels.

Posts go in `videos` and `video_snapshots`, like YouTube videos, under an account whose
platform is "instagram". No verdict, score or advice is computed for them. The token is stored
encrypted and is never returned or logged.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from datetime import UTC, datetime, timedelta

from viewflare.content import history
from viewflare.content.videos import REMOVED_KEPT_DAYS
from viewflare.core import features, switch
from viewflare.core.config import Settings
from viewflare.core.db import transaction
from viewflare.core.vault import Vault, VaultError
from viewflare.platforms import instagram_api
from viewflare.platforms.instagram_api import InstagramError

JOB = "instagram"
INTERVAL = timedelta(hours=1)
# Each post's figures are one call each: new posts hourly, older ones once a day, and never
# more than this many in one run (the rest follows at the next one).
MAX_INSIGHTS = 200
RECENT = timedelta(days=7)
RECENT_EVERY = timedelta(minutes=50)
OLD_EVERY = timedelta(hours=23)
MAX_TOKEN_CHARS = 1024

RECONNECT = "The token no longer works. Generate a new one in your Meta app and connect again."
SLOW_DOWN = "Instagram asked to slow down. The rest follows at the next refresh."
NO_INSIGHTS = "The token can't read insights. Add instagram_manage_insights."
NO_FIGURES = "Instagram gave no figures for any post."

log = logging.getLogger(__name__)
_lock = threading.Lock()


class ConnectError(ValueError):
    """Why an account could not be connected. Safe to show."""


class SeveralAccounts(Exception):
    """The token covers several accounts and the channel does not say which: ask."""

    def __init__(self, accounts: list[dict]):
        super().__init__("This token covers several accounts.")
        self.accounts = accounts


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _vault(settings: Settings) -> Vault:
    if not settings.secret_key:
        raise ConnectError("ViewFlare has no secret key to protect the token with.")
    return Vault(settings.secret_key)


# --- Connect and disconnect --------------------------------------------------------------


def connect(
    conn: sqlite3.Connection,
    settings: Settings,
    channel_id: int | None,
    token: str,
    user_id: str | None = None,
) -> tuple[int, list[int]]:
    """Store the token on the channel's Instagram account; returns the channel and account IDs.

    Without a `channel_id` a channel named after the account is created with it, in one
    transaction: a refused token leaves nothing behind.

    A token may cover several accounts. Only the one linked to the channel is taken: by
    platform ID once known, else by the username of the pasted link. A channel without a link
    takes the token's account when there is just one, or the one picked (`user_id`).
    Nothing is ever guessed.
    """
    token = token.strip()
    if (
        not token
        or len(token) > MAX_TOKEN_CHARS
        or not (token.isascii() and token.isprintable())
        or len(token.split()) != 1
    ):
        raise ConnectError("Paste the whole token, without spaces.")
    if not switch.network_on(conn, "instagram"):
        raise ConnectError("Instagram is turned off in Settings.")
    vault = _vault(settings)
    try:
        covered = instagram_api.accounts(token)
    except InstagramError as exc:
        if exc.needs_reconnect:
            raise ConnectError("Instagram refused this token. Generate a new one.") from None
        raise ConnectError(str(exc)) from None
    now = _iso(datetime.now(UTC))
    try:
        with transaction(conn):
            linked = (
                []
                if channel_id is None
                else conn.execute(
                    "SELECT id, platform_id, handle FROM accounts WHERE channel_id = ? "
                    "AND platform = 'instagram' AND archived_at IS NULL ORDER BY id",
                    (channel_id,),
                ).fetchall()
            )
            if not linked and user_id is not None:
                covered = [profile for profile in covered if profile.user_id == user_id]
            if not covered:
                raise ConnectError("This token covers no Instagram account.")
            if not linked and len(covered) > 1:
                raise SeveralAccounts([_choice(conn, profile) for profile in covered])
            if channel_id is None:
                channel_id = conn.execute(
                    "INSERT INTO channels (name) VALUES (?)", (covered[0].username[:100],)
                ).lastrowid
            connected = []
            for account_id, profile in _accounts_for(conn, channel_id, linked, covered):
                conn.execute(
                    "UPDATE accounts SET platform_id = ?, handle = ?, url = ? WHERE id = ?",
                    (
                        profile.user_id,
                        f"@{profile.username}",
                        f"https://www.instagram.com/{profile.username}",
                        account_id,
                    ),
                )
                conn.execute(
                    "INSERT OR REPLACE INTO instagram_connections "
                    "(account_id, access_token, connected_at) VALUES (?, ?, ?)",
                    (account_id, vault.encrypt(token), now),
                )
                connected.append(account_id)
    except sqlite3.IntegrityError:
        # Another request linked the same account between our check and our insert.
        raise ConnectError("This account was just added to another channel.") from None
    return channel_id, connected


def _choice(conn: sqlite3.Connection, profile: instagram_api.Profile) -> dict:
    """One account to pick from, with the channel that already holds it, if any."""
    holder = conn.execute(
        "SELECT c.name FROM accounts a JOIN channels c ON c.id = a.channel_id "
        "WHERE a.platform = 'instagram' AND (a.platform_id = ? "
        "OR (a.platform_id IS NULL AND lower(a.handle) = ?))",
        (profile.user_id, f"@{profile.username}".lower()),
    ).fetchone()
    return {
        "user_id": profile.user_id,
        "username": profile.username,
        "channel": holder["name"] if holder else None,
    }


def _names(profiles: list[instagram_api.Profile]) -> str:
    return ", ".join(f"@{p.username}" for p in profiles)


def _accounts_for(
    conn: sqlite3.Connection,
    channel_id: int,
    linked: list[sqlite3.Row],
    covered: list[instagram_api.Profile],
) -> list[tuple[int, instagram_api.Profile]]:
    """The channel's accounts the token covers, with what Instagram says of each."""
    if linked:
        found = []
        for row in linked:
            for profile in covered:
                if row["platform_id"] == profile.user_id or (
                    row["platform_id"] is None
                    and (row["handle"] or "").lower() == f"@{profile.username}".lower()
                ):
                    _check_free(conn, channel_id, profile)
                    found.append((row["id"], profile))
                    break
        if not found:
            others = ", ".join(row["handle"] or "another account" for row in linked)
            raise ConnectError(f"This token is for {_names(covered)}, not {others}.")
        return found
    profile = covered[0]
    known = _check_free(conn, channel_id, profile)
    if known is not None:  # an account left without a channel: take it back, with its history
        conn.execute("UPDATE accounts SET channel_id = ? WHERE id = ?", (channel_id, known))
        return [(known, profile)]
    account_id = conn.execute(
        "INSERT INTO accounts (channel_id, platform, platform_id, handle, url) "
        "VALUES (?, 'instagram', ?, ?, '')",
        (channel_id, profile.user_id, f"@{profile.username}"),
    ).lastrowid
    return [(account_id, profile)]


def _check_free(
    conn: sqlite3.Connection, channel_id: int, profile: instagram_api.Profile
) -> int | None:
    """Refuse an account held by another channel or archived; else its row ID, if it has one."""
    holder = conn.execute(
        "SELECT a.id, a.channel_id, a.archived_at, c.name FROM accounts a "
        "LEFT JOIN channels c ON c.id = a.channel_id WHERE a.platform = 'instagram' "
        "AND (a.platform_id = ? OR (a.platform_id IS NULL AND lower(a.handle) = ?)) "
        "ORDER BY a.platform_id IS NULL, a.channel_id IS NOT ?",
        (profile.user_id, f"@{profile.username}".lower(), channel_id),
    ).fetchone()
    if holder is None:
        return None
    if holder["channel_id"] is not None and holder["channel_id"] != channel_id:
        raise ConnectError(f"@{profile.username} belongs to the channel {holder['name']}.")
    if holder["channel_id"] == channel_id and holder["archived_at"] is not None:
        raise ConnectError(f"@{profile.username} is archived. Restore it first.")
    return holder["id"]


def disconnect(conn: sqlite3.Connection, account_id: int) -> None:
    """Forget the token. The posts and their history stay."""
    with transaction(conn):
        conn.execute("DELETE FROM instagram_connections WHERE account_id = ?", (account_id,))


def states(conn: sqlite3.Connection) -> dict[int, dict]:
    """What Settings shows for each connected account, by account ID. Never the token."""
    paused = features.disabled_channels(conn, "video_stats")
    off = not switch.network_on(conn, "instagram")
    return {
        row["account_id"]: {
            "connected": True,
            "needs_reconnect": bool(row["needs_reconnect"]),
            "paused": off or row["channel_id"] in paused,
            "posts": row["posts"],
            "synced_at": row["synced_at"],
            "error": row["error"],
        }
        for row in conn.execute(
            "SELECT i.account_id, a.channel_id, i.needs_reconnect, i.synced_at, i.error, "
            "(SELECT count(*) FROM videos v WHERE v.account_id = i.account_id "
            "AND v.removed_at IS NULL) AS posts FROM instagram_connections i "
            "JOIN accounts a ON a.id = i.account_id"
        )
    }


# --- Refresh -----------------------------------------------------------------------------

_ACTIVE = (
    "SELECT i.*, a.platform_id, a.channel_id FROM instagram_connections i "
    "JOIN accounts a ON a.id = i.account_id JOIN channels c ON c.id = a.channel_id "
    "WHERE i.needs_reconnect = 0 AND a.archived_at IS NULL AND c.archived_at IS NULL "
    "ORDER BY i.account_id"
)


def is_due(conn: sqlite3.Connection, now: datetime) -> bool:
    if not switch.network_on(conn, "instagram"):
        return False
    accounts = conn.execute(_ACTIVE).fetchall()
    if not accounts:
        return False
    paused = features.disabled_channels(conn, "video_stats")
    if any(
        a["synced_at"] is None and a["error"] is None and a["channel_id"] not in paused
        for a in accounts
    ):
        return True  # just connected
    run = conn.execute("SELECT started_at FROM job_runs WHERE job = ?", (JOB,)).fetchone()
    if run is None:
        return True
    since = now - datetime.fromisoformat(run["started_at"])
    return since >= INTERVAL or since < timedelta(0)


def run_once(conn: sqlite3.Connection, settings: Settings) -> None:
    """Refresh every connected account and record how it went."""
    with transaction(conn):
        conn.execute(
            "INSERT OR REPLACE INTO job_runs (job, started_at) VALUES (?, ?)",
            (JOB, _iso(datetime.now(UTC))),
        )
    errors = sync_all(conn, settings)
    with transaction(conn):
        conn.execute(
            "UPDATE job_runs SET finished_at = ?, ok = ?, message = ? WHERE job = ?",
            (_iso(datetime.now(UTC)), not errors, errors[0] if errors else None, JOB),
        )


def sync_all(
    conn: sqlite3.Connection, settings: Settings, account_id: int | None = None
) -> list[str]:
    """Refresh the connected accounts, or one. An account that fails never stops the others."""
    errors: list[str] = []
    with _lock:
        for row in conn.execute(_ACTIVE).fetchall():
            if account_id not in (None, row["account_id"]):
                continue
            if not switch.network_on(conn, "instagram"):  # also when turned off mid-run
                break
            try:
                error = _sync_account(conn, settings, row)
            except VaultError:
                error = RECONNECT
                _fail(conn, row["account_id"], error, reconnect=True)
            except InstagramError as exc:
                if exc.needs_reconnect:
                    error = RECONNECT
                elif exc.rate_limited:
                    error = SLOW_DOWN
                else:
                    error = str(exc)
                _fail(conn, row["account_id"], error, reconnect=exc.needs_reconnect)
            except Exception as exc:  # one odd account must not stop the others
                log.error("Instagram refresh failed (%s)", type(exc).__name__)
                error = f"Unexpected error ({type(exc).__name__}). See the ViewFlare logs."
                _fail(conn, row["account_id"], error)
            if error:
                errors.append(error)
    return errors


def _fail(conn: sqlite3.Connection, account_id: int, error: str, reconnect: bool = False) -> None:
    with transaction(conn):
        conn.execute(
            "UPDATE instagram_connections SET error = ?, needs_reconnect = ? WHERE account_id = ?",
            (error, int(reconnect), account_id),
        )


def _sync_account(conn: sqlite3.Connection, settings: Settings, row: sqlite3.Row) -> str | None:
    """Fetch one account. Returns what went wrong for part of it, after storing the rest."""
    account_id, channel_id = row["account_id"], row["channel_id"]
    token = _vault(settings).decrypt(row["access_token"])
    if not features.is_enabled(conn, channel_id, "video_stats"):
        return None
    media = instagram_api.list_media(token, row["platform_id"])
    now = datetime.now(UTC).replace(microsecond=0)
    figures, error = _insights(conn, token, account_id, media, now)
    _store(
        conn,
        account_id,
        media,
        figures,
        now,
        features.is_enabled(conn, channel_id, "stats_history"),
    )
    if error is None and _no_figures(conn, account_id):
        error = NO_FIGURES
    with transaction(conn):
        conn.execute(
            "UPDATE instagram_connections SET synced_at = ?, error = ? WHERE account_id = ?",
            (_iso(now), error, account_id),
        )
    return error


def _no_figures(conn: sqlite3.Connection, account_id: int) -> bool:
    """Every post was asked for and none has a figure: something is wrong, say so."""
    row = conn.execute(
        "SELECT count(*) AS posts, count(insights_at) AS asked, "
        "count(coalesce(views, reach, shares, saves)) AS found FROM videos "
        "WHERE account_id = ? AND removed_at IS NULL",
        (account_id,),
    ).fetchone()
    return row["posts"] > 0 and row["asked"] == row["posts"] and row["found"] == 0


def _insights(
    conn: sqlite3.Connection,
    token: str,
    account_id: int,
    media: list[instagram_api.Media],
    now: datetime,
) -> tuple[dict[str, dict[str, float] | None], str | None]:
    """The figures of the posts due for them, by media ID (None: Instagram has none)."""
    fetched = {
        r["platform_id"]: r["insights_at"]
        for r in conn.execute(
            "SELECT platform_id, insights_at FROM videos WHERE account_id = ?", (account_id,)
        )
    }

    def is_due(item: instagram_api.Media) -> bool:
        last = fetched.get(item.media_id)
        if last is None:
            return True
        recent = now - datetime.fromisoformat(item.published_at) < RECENT
        return now - datetime.fromisoformat(last) >= (RECENT_EVERY if recent else OLD_EVERY)

    due = sorted((m for m in media if is_due(m)), key=lambda m: m.published_at, reverse=True)
    due.sort(key=lambda m: fetched.get(m.media_id) is not None)  # never fetched first
    found: dict[str, dict[str, float] | None] = {}
    for item in due[:MAX_INSIGHTS]:
        try:
            found[item.media_id] = instagram_api.insights(
                token, item.media_id, item.media_type == "reel"
            )
        except InstagramError as exc:
            if exc.needs_reconnect:
                raise
            if exc.refused:
                found[item.media_id] = None
                continue
            if exc.rate_limited:
                return found, SLOW_DOWN
            return found, NO_INSIGHTS if exc.not_permitted else str(exc)
    return found, None


def _store(
    conn: sqlite3.Connection,
    account_id: int,
    media: list[instagram_api.Media],
    figures: dict[str, dict[str, float] | None],
    now: datetime,
    keep_history: bool,
) -> None:
    synced_at = _iso(now)
    with transaction(conn):
        conn.executemany(
            "INSERT INTO videos (account_id, platform_id, media_type, title, published_at, "
            "thumbnail_url, likes, comments, synced_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (account_id, platform_id) DO UPDATE SET "
            "media_type = excluded.media_type, title = excluded.title, "
            "published_at = excluded.published_at, thumbnail_url = excluded.thumbnail_url, "
            "likes = excluded.likes, comments = excluded.comments, "
            "synced_at = excluded.synced_at, removed_at = NULL",
            [
                (
                    account_id,
                    m.media_id,
                    m.media_type,
                    m.title,
                    m.published_at,
                    m.thumbnail_url,
                    m.likes,
                    m.comments,
                    synced_at,
                )
                for m in media
            ],
        )
        for media_id, values in figures.items():
            if values is None:  # nothing to get: keep what was there, ask again later
                conn.execute(
                    "UPDATE videos SET insights_at = ? WHERE account_id = ? AND platform_id = ?",
                    (synced_at, account_id, media_id),
                )
                continue
            watched = values.get("ig_reels_avg_watch_time")  # milliseconds
            conn.execute(
                "UPDATE videos SET views = ?, reach = ?, shares = ?, saves = ?, "
                "avg_watch_seconds = ?, likes = coalesce(likes, ?), "
                "comments = coalesce(comments, ?), insights_at = ? "
                "WHERE account_id = ? AND platform_id = ?",
                (
                    values.get("views"),
                    values.get("reach"),
                    values.get("shares"),
                    values.get("saved"),
                    None if watched is None else watched / 1000,
                    values.get("likes"),
                    values.get("comments"),
                    synced_at,
                    account_id,
                    media_id,
                ),
            )
        conn.execute(
            "UPDATE videos SET removed_at = coalesce(removed_at, ?) WHERE account_id = ? "
            "AND platform_id NOT IN (SELECT value FROM json_each(?))",
            (synced_at, account_id, json.dumps([m.media_id for m in media])),
        )
        conn.execute(
            "DELETE FROM videos WHERE account_id = ? "
            "AND removed_at < strftime('%Y-%m-%dT%H:%M:%SZ', ?, ?)",
            (account_id, synced_at, f"-{REMOVED_KEPT_DAYS} days"),
        )
        if keep_history:
            taken_at = int(now.timestamp())
            history.record_snapshots(conn, account_id, taken_at)
            history.thin_snapshots(conn, account_id, taken_at)
