"""Instagram accounts: connect with a pasted token, then fetch posts and reels.

Posts go in `videos` and `video_snapshots`, like YouTube videos, under an account whose
platform is "instagram". No verdict, score or advice is computed for them. The token is stored
encrypted and is never returned or logged.
"""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime, timedelta

from psycopg import IntegrityError

from viewflare.content import history
from viewflare.content.videos import REMOVED_KEPT_DAYS
from viewflare.core import features, switch
from viewflare.core.config import Settings
from viewflare.core.db import Connection, Row, transaction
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
    conn: Connection,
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
                    "SELECT id, platform_id, handle FROM accounts WHERE user_id = "
                    "viewflare_user_id() AND channel_id = %s "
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
                    "INSERT INTO channels (name) VALUES (%s) RETURNING id",
                    (covered[0].username[:100],),
                ).fetchone()[0]
            connected = []
            for account_id, profile in _accounts_for(conn, channel_id, linked, covered):
                conn.execute(
                    "UPDATE accounts SET platform_id = %s, handle = %s, url = %s WHERE id = %s",
                    (
                        profile.user_id,
                        f"@{profile.username}",
                        f"https://www.instagram.com/{profile.username}",
                        account_id,
                    ),
                )
                conn.execute(
                    "INSERT INTO instagram_connections "
                    "(account_id, access_token, connected_at) VALUES (%s, %s, %s) "
                    "ON CONFLICT (account_id) DO UPDATE SET "
                    "access_token = excluded.access_token, "
                    "connected_at = excluded.connected_at, "
                    "needs_reconnect = false, synced_at = NULL, error = NULL",
                    (account_id, vault.encrypt(token), now),
                )
                connected.append(account_id)
    except IntegrityError:
        # Another request linked the same account between our check and our insert.
        raise ConnectError("This account was just added to another channel.") from None
    return channel_id, connected


def _choice(conn: Connection, profile: instagram_api.Profile) -> dict:
    """One account to pick from, with the channel that already holds it, if any."""
    holder = conn.execute(
        "SELECT c.name FROM accounts a JOIN channels c ON c.id = a.channel_id "
        "WHERE a.user_id = viewflare_user_id() AND a.platform = 'instagram' "
        "AND (a.platform_id = %s "
        "OR (a.platform_id IS NULL AND lower(a.handle) = %s))",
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
    conn: Connection,
    channel_id: int,
    linked: list[Row],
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
        conn.execute("UPDATE accounts SET channel_id = %s WHERE id = %s", (channel_id, known))
        return [(known, profile)]
    account_id = conn.execute(
        "INSERT INTO accounts (channel_id, platform, platform_id, handle, url) "
        "VALUES (%s, 'instagram', %s, %s, '') RETURNING id",
        (channel_id, profile.user_id, f"@{profile.username}"),
    ).fetchone()[0]
    return [(account_id, profile)]


def _check_free(conn: Connection, channel_id: int, profile: instagram_api.Profile) -> int | None:
    """Refuse an account held by another channel or archived; else its row ID, if it has one."""
    holder = conn.execute(
        "SELECT a.id, a.channel_id, a.archived_at, c.name FROM accounts a "
        "LEFT JOIN channels c ON c.id = a.channel_id WHERE a.user_id = viewflare_user_id() "
        "AND a.platform = 'instagram' "
        "AND (a.platform_id = %s OR (a.platform_id IS NULL AND lower(a.handle) = %s)) "
        "ORDER BY a.platform_id IS NULL, a.channel_id IS DISTINCT FROM %s",
        (profile.user_id, f"@{profile.username}".lower(), channel_id),
    ).fetchone()
    if holder is None:
        return None
    if holder["channel_id"] is not None and holder["channel_id"] != channel_id:
        raise ConnectError(f"@{profile.username} belongs to the channel {holder['name']}.")
    if holder["channel_id"] == channel_id and holder["archived_at"] is not None:
        raise ConnectError(f"@{profile.username} is archived. Restore it first.")
    return holder["id"]


def disconnect(conn: Connection, account_id: int) -> None:
    """Forget the token, and what only the owner of the account can see: reach, saves,
    shares and watch time. The posts, their views, likes and comments stay."""
    with transaction(conn):
        conn.execute(
            "DELETE FROM instagram_connections WHERE user_id = viewflare_user_id() "
            "AND account_id = %s",
            (account_id,),
        )
        conn.execute(
            "UPDATE videos SET reach = NULL, saves = NULL, shares = NULL, "
            "avg_watch_seconds = NULL, insights_at = NULL WHERE user_id = viewflare_user_id() "
            "AND account_id = (SELECT id FROM accounts WHERE user_id = viewflare_user_id() "
            "AND id = %s AND platform = 'instagram')",
            (account_id,),
        )
        conn.execute(
            "UPDATE video_snapshots SET reach = NULL, saves = NULL, shares = NULL, "
            "avg_watch_seconds = NULL WHERE user_id = viewflare_user_id() AND video_id IN "
            "(SELECT v.id FROM videos v JOIN accounts a ON a.id = v.account_id "
            "WHERE v.user_id = viewflare_user_id() AND a.id = %s AND a.platform = 'instagram')",
            (account_id,),
        )


def states(conn: Connection) -> dict[int, dict]:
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
            "JOIN accounts a ON a.id = i.account_id WHERE i.user_id = viewflare_user_id()"
        )
    }


# --- Refresh -----------------------------------------------------------------------------

_ACTIVE = (
    "SELECT i.*, a.platform_id, a.channel_id FROM instagram_connections i "
    "JOIN accounts a ON a.id = i.account_id JOIN channels c ON c.id = a.channel_id "
    "WHERE i.user_id = viewflare_user_id() AND NOT i.needs_reconnect "
    "AND a.archived_at IS NULL AND c.archived_at IS NULL "
    "ORDER BY i.account_id"
)


def is_due(conn: Connection, now: datetime) -> bool:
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
    run = conn.execute(
        "SELECT started_at FROM job_runs WHERE user_id = viewflare_user_id() AND job = %s", (JOB,)
    ).fetchone()
    if run is None:
        return True
    since = now - datetime.fromisoformat(run["started_at"])
    return since >= INTERVAL or since < timedelta(0)


def run_once(conn: Connection, settings: Settings) -> None:
    """Refresh every connected account and record how it went."""
    with transaction(conn):
        conn.execute(
            "INSERT INTO job_runs (job, started_at) VALUES (%s, %s) "
            "ON CONFLICT (user_id, job) DO UPDATE SET started_at = excluded.started_at, "
            "finished_at = NULL, ok = NULL, message = NULL",
            (JOB, _iso(datetime.now(UTC))),
        )
    errors = sync_all(conn, settings)
    with transaction(conn):
        conn.execute(
            "UPDATE job_runs SET finished_at = %s, ok = %s, message = %s WHERE user_id = "
            "viewflare_user_id() AND job = %s",
            (_iso(datetime.now(UTC)), not errors, errors[0] if errors else None, JOB),
        )


def sync_all(conn: Connection, settings: Settings, account_id: int | None = None) -> list[str]:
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


def _fail(conn: Connection, account_id: int, error: str, reconnect: bool = False) -> None:
    with transaction(conn):
        conn.execute(
            "UPDATE instagram_connections SET error = %s, needs_reconnect = %s WHERE "
            "account_id = %s",
            (error, reconnect, account_id),
        )


def _sync_account(conn: Connection, settings: Settings, row: Row) -> str | None:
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
            "UPDATE instagram_connections SET synced_at = %s, error = %s WHERE account_id = %s",
            (_iso(now), error, account_id),
        )
    return error


def _no_figures(conn: Connection, account_id: int) -> bool:
    """Every post was asked for and none has a figure: something is wrong, say so."""
    row = conn.execute(
        "SELECT count(*) AS posts, count(insights_at) AS asked, "
        "count(coalesce(views, reach, shares, saves)) AS found FROM videos "
        "WHERE account_id = %s AND removed_at IS NULL",
        (account_id,),
    ).fetchone()
    return row["posts"] > 0 and row["asked"] == row["posts"] and row["found"] == 0


def _insights(
    conn: Connection,
    token: str,
    account_id: int,
    media: list[instagram_api.Media],
    now: datetime,
) -> tuple[dict[str, dict[str, float] | None], str | None]:
    """The figures of the posts due for them, by media ID (None: Instagram has none)."""
    fetched = {
        r["platform_id"]: r["insights_at"]
        for r in conn.execute(
            "SELECT platform_id, insights_at FROM videos WHERE account_id = %s", (account_id,)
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
    conn: Connection,
    account_id: int,
    media: list[instagram_api.Media],
    figures: dict[str, dict[str, float] | None],
    now: datetime,
    keep_history: bool,
) -> None:
    synced_at = _iso(now)
    with transaction(conn):
        # Disconnected while it was read: what was fetched must not come back. The lock makes a
        # disconnection wait for this write, then erase it.
        if not conn.execute(
            "SELECT 1 FROM instagram_connections WHERE user_id = viewflare_user_id() "
            "AND account_id = %s FOR KEY SHARE",
            (account_id,),
        ).fetchone():
            return
        conn.executemany(
            "INSERT INTO videos (account_id, platform_id, media_type, title, published_at, "
            "thumbnail_url, likes, comments, synced_at) VALUES (%s, %s, %s, %s, %s, %s, %s, "
            "%s, %s) "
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
                    "UPDATE videos SET insights_at = %s WHERE account_id = %s AND platform_id = %s",
                    (synced_at, account_id, media_id),
                )
                continue
            watched = values.get("ig_reels_avg_watch_time")  # milliseconds
            conn.execute(
                "UPDATE videos SET views = %s, reach = %s, shares = %s, saves = %s, "
                "avg_watch_seconds = %s, likes = coalesce(likes, %s), "
                "comments = coalesce(comments, %s), insights_at = %s "
                "WHERE account_id = %s AND platform_id = %s",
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
            "UPDATE videos SET removed_at = coalesce(removed_at, %s) WHERE account_id = %s "
            "AND platform_id <> ALL(%s::text[])",
            (synced_at, account_id, [m.media_id for m in media]),
        )
        conn.execute(
            "DELETE FROM videos WHERE account_id = %s "
            "AND removed_at < %s::timestamptz - make_interval(days => %s)",
            (account_id, synced_at, REMOVED_KEPT_DAYS),
        )
        if keep_history:
            taken_at = int(now.timestamp())
            history.record_snapshots(conn, account_id, taken_at)
            history.thin_snapshots(conn, account_id, taken_at)
