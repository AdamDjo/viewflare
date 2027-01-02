"""TikTok accounts: sign in with the user's own TikTok app, then fetch their public videos.

Videos go in `videos` and `video_snapshots`, like YouTube videos, under an account whose
platform is "tiktok". No verdict, score or advice is computed for them. Tokens are stored
encrypted and are never returned or logged. Without the app keys nothing calls TikTok.
"""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime, timedelta

from psycopg import IntegrityError

from viewflare.channels import revocations
from viewflare.content import history
from viewflare.content.videos import REMOVED_KEPT_DAYS
from viewflare.core import features, switch
from viewflare.core.config import Settings
from viewflare.core.db import Connection, Row, another_user_has, transaction
from viewflare.core.vault import Vault, VaultError
from viewflare.platforms import tiktok_api
from viewflare.platforms.tiktok_api import TikTokError

JOB = "tiktok"
INTERVAL = timedelta(hours=1)
# An access token this close to its end is renewed before it is used.
RENEW_EARLY_SECONDS = 300
STATE_MAX_AGE_SECONDS = 600
MAX_PENDING_STATES = 20

RECONNECT = "TikTok no longer accepts this sign-in. Connect TikTok again."
SLOW_DOWN = "TikTok asked to slow down. The videos are read again at the next refresh."

log = logging.getLogger(__name__)
_lock = threading.Lock()


class ConnectError(ValueError):
    """Why an account could not be connected. Safe to show.

    `code` is the fixed word the page is given: expired, denied, in_use, wrong_account or failed.
    """

    def __init__(self, message: str, code: str = "failed"):
        super().__init__(message)
        self.code = code


class _Gone(Exception):
    """The account was disconnected or connected again while it was being read."""


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _now() -> int:
    return int(datetime.now(UTC).timestamp())


def configured(settings: Settings) -> bool:
    return bool(
        settings.tiktok_client_key and settings.tiktok_client_secret and settings.secret_key
    )


def _require_on(conn: Connection) -> None:
    if not switch.network_on(conn, "tiktok"):
        raise ConnectError("TikTok is turned off in Settings.")


def _require_configured(settings: Settings) -> Vault:
    if not configured(settings):
        raise ConnectError("Add TIKTOK_CLIENT_KEY and TIKTOK_CLIENT_SECRET to the .env file.")
    return Vault(settings.secret_key)


# --- Connect and disconnect --------------------------------------------------------------


def begin_connect(conn: Connection, settings: Settings, channel_id: int | None) -> str:
    """TikTok's sign-in URL, for a channel or (without `channel_id`) for a new one."""
    _require_on(conn)
    _require_configured(settings)
    if channel_id is not None:
        _need_open_channel(conn, channel_id)
    state, verifier = tiktok_api.new_state()
    now = _now()
    with transaction(conn):
        conn.execute(
            "DELETE FROM tiktok_oauth_states WHERE user_id = viewflare_user_id() "
            "AND created_at < %s",
            (now - STATE_MAX_AGE_SECONDS,),
        )
        conn.execute(
            "DELETE FROM tiktok_oauth_states WHERE user_id = viewflare_user_id() "
            "AND state NOT IN (SELECT state FROM tiktok_oauth_states "
            "WHERE user_id = viewflare_user_id() ORDER BY created_at DESC LIMIT %s)",
            (MAX_PENDING_STATES - 1,),
        )
        conn.execute(
            "INSERT INTO tiktok_oauth_states (state, channel_id, code_verifier, created_at) "
            "VALUES (%s, %s, %s, %s)",
            (state, channel_id, verifier, now),
        )
    return tiktok_api.authorization_url(
        settings.tiktok_client_key, settings.tiktok_redirect_uri, state, verifier
    )


def _need_open_channel(conn: Connection, channel_id: int) -> None:
    row = conn.execute(
        "SELECT archived_at FROM channels WHERE user_id = viewflare_user_id() AND id = %s",
        (channel_id,),
    ).fetchone()
    if row is None:
        raise ConnectError("This channel no longer exists.")
    if row["archived_at"] is not None:
        raise ConnectError("Restore this channel first.")


def cancel_connect(conn: Connection, state: str) -> None:
    """Forget a sign-in the user gave up on."""
    with transaction(conn):
        conn.execute(
            "DELETE FROM tiktok_oauth_states WHERE user_id = viewflare_user_id() AND state = %s",
            (state,),
        )


def finish_connect(
    conn: Connection, settings: Settings, state: str, code: str
) -> tuple[str, int, int]:
    """Handle TikTok's reply: check the state, exchange the code, store the tokens.

    Returns what happened (`added`: a new channel, `linked`: an account added to a channel,
    `connected`: an account the channel already had), the channel ID and the account ID.
    A refused sign-in stores nothing.
    """
    _require_on(conn)
    vault = _require_configured(settings)
    with transaction(conn):  # single use, and atomic: two callbacks can't both take the same state
        row = conn.execute(
            "DELETE FROM tiktok_oauth_states WHERE user_id = viewflare_user_id() AND state = %s "
            "RETURNING channel_id, code_verifier, created_at",
            (state,),
        ).fetchone()
    if row is None or _now() - row["created_at"] > STATE_MAX_AGE_SECONDS:
        raise ConnectError("This sign-in link expired. Start again.", "expired")
    try:
        tokens = tiktok_api.exchange_code(
            settings.tiktok_client_key,
            settings.tiktok_client_secret,
            settings.tiktok_redirect_uri,
            code,
            row["code_verifier"],
        )
    except TikTokError as exc:
        raise ConnectError(str(exc)) from None
    try:
        if not tiktok_api.has_required_scopes(tokens.scope):
            raise ConnectError(
                "TikTok did not give every read permission. Connect again and keep them all.",
                "denied",
            )
        try:
            profile = tiktok_api.user_info(tokens.access_token)
        except TikTokError as exc:
            raise ConnectError(str(exc)) from None
        try:
            with transaction(
                conn
            ):  # the channel (if new), the account and its tokens are saved together
                return _store_connection(conn, vault, row["channel_id"], profile, tokens)
        except IntegrityError:
            raise ConnectError("This account was just added elsewhere.", "in_use") from None
    except ConnectError:
        _forget(conn, settings, tokens)
        raise


def _forget(conn: Connection, settings: Settings, tokens: tiktok_api.Tokens) -> None:
    """Revoke a refused sign-in, unless it is of an account that is connected: TikTok could
    drop the working sign-in with it."""
    query = "SELECT 1 FROM tiktok_connections WHERE user_id = viewflare_user_id() AND open_id = %s"
    mine = conn.execute(query, (tokens.open_id,)).fetchone()
    if not mine and not another_user_has(conn, query, (tokens.open_id,)):
        tiktok_api.revoke(
            settings.tiktok_client_key, settings.tiktok_client_secret, tokens.access_token
        )


def _store_connection(
    conn: Connection,
    vault: Vault,
    channel_id: int | None,
    profile: tiktok_api.Profile,
    tokens: tiktok_api.Tokens,
) -> tuple[str, int, int]:
    """Runs in the caller's transaction: raising ConnectError undoes all of it."""
    handle = f"@{profile.username}"
    url = f"https://www.tiktok.com/{handle}"
    linked = []
    if channel_id is not None:
        _need_open_channel(conn, channel_id)
        linked = conn.execute(
            "SELECT id, platform_id, handle FROM accounts WHERE user_id = viewflare_user_id() "
            "AND channel_id = %s "
            "AND platform = 'tiktok' AND archived_at IS NULL ORDER BY id",
            (channel_id,),
        ).fetchall()
    # By platform ID once known, else by the username of the pasted link. Never by name.
    account_id = next(
        (
            row["id"]
            for row in linked
            if row["platform_id"] == profile.user_id
            or (row["platform_id"] is None and (row["handle"] or "").lower() == handle.lower())
        ),
        None,
    )
    if linked and account_id is None:
        others = ", ".join(row["handle"] or "another account" for row in linked)
        raise ConnectError(f"You signed in as {handle}, not {others}.", "wrong_account")
    holder = conn.execute(
        "SELECT a.id, a.channel_id, a.archived_at, c.name FROM accounts a "
        "LEFT JOIN channels c ON c.id = a.channel_id WHERE a.user_id = viewflare_user_id() "
        "AND a.platform = 'tiktok' "
        "AND (a.platform_id = %s OR (a.platform_id IS NULL AND lower(a.handle) = lower(%s))) "
        "ORDER BY a.platform_id IS NULL, a.channel_id IS DISTINCT FROM %s",
        (profile.user_id, handle, channel_id),
    ).fetchone()
    if holder is not None and holder["channel_id"] is not None:
        if holder["channel_id"] != channel_id:
            raise ConnectError(f"{handle} belongs to the channel {holder['name']}.", "in_use")
        if holder["archived_at"] is not None:
            raise ConnectError(f"{handle} is archived. Restore it first.", "in_use")

    outcome = "connected" if account_id is not None else "linked"
    if channel_id is None:
        channel_id = conn.execute(
            "INSERT INTO channels (name) VALUES (%s) RETURNING id",
            ((profile.display_name or profile.username)[:100],),
        ).fetchone()[0]
        outcome = "added"
    if account_id is None and holder is not None:  # left without a channel: take it back
        account_id = holder["id"]
    if account_id is None:
        account_id = conn.execute(
            "INSERT INTO accounts (channel_id, platform, platform_id, handle, url) "
            "VALUES (%s, 'tiktok', %s, %s, %s) RETURNING id",
            (channel_id, profile.user_id, handle, url),
        ).fetchone()[0]
    conn.execute(
        "UPDATE accounts SET channel_id = %s, platform_id = %s, handle = %s, url = %s, "
        "archived_at = NULL WHERE id = %s",
        (channel_id, profile.user_id, handle, url, account_id),
    )
    now = _now()
    conn.execute(
        "INSERT INTO tiktok_connections (account_id, open_id, access_token, "
        "refresh_token, access_expires_at, refresh_expires_at, scope, connected_at) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (account_id) DO UPDATE SET open_id = excluded.open_id, "
        "access_token = excluded.access_token, refresh_token = excluded.refresh_token, "
        "access_expires_at = excluded.access_expires_at, "
        "refresh_expires_at = excluded.refresh_expires_at, scope = excluded.scope, "
        "connected_at = excluded.connected_at, "
        "needs_reconnect = false, synced_at = NULL, error = NULL",
        (
            account_id,
            tokens.open_id,
            vault.encrypt(tokens.access_token),
            vault.encrypt(tokens.refresh_token),
            now + tokens.expires_in,
            now + tokens.refresh_expires_in,
            tokens.scope,
            _iso(datetime.now(UTC)),
        ),
    )
    return outcome, channel_id, account_id


def disconnect(conn: Connection, settings: Settings, account_id: int) -> None:
    """Forget the tokens, and ask TikTok to forget them too. The videos and history stay:
    TikTok gives only public figures."""
    pending = []
    with transaction(conn):
        row = conn.execute(
            "DELETE FROM tiktok_connections WHERE user_id = viewflare_user_id() "
            "AND account_id = %s "
            "RETURNING open_id, access_token, refresh_token, access_expires_at",
            (account_id,),
        ).fetchone()
        if row is not None and settings.secret_key:
            pending.append(queue_revocation(conn, settings.secret_key, row))
    revocations.attempt(conn, settings, pending)


def queue_revocation(conn: Connection, secret_key: str, row: Row) -> str:
    """Remember to revoke the sign-in of a `tiktok_connections` row."""
    return revocations.queue(
        conn,
        secret_key,
        "tiktok",
        row["open_id"],
        row["refresh_token"],
        row["access_token"],
        row["access_expires_at"],
    )


def states(conn: Connection) -> dict[int, dict]:
    """What the pages may show of each connected account, by account ID. Never a token."""
    paused = features.disabled_channels(conn, "video_stats")
    off = not switch.network_on(conn, "tiktok")
    return {
        row["account_id"]: {
            "connected": True,
            "needs_reconnect": bool(row["needs_reconnect"]),
            "paused": off or row["channel_id"] in paused,
            "videos": row["videos"],
            "synced_at": row["synced_at"],
            "error": row["error"],
        }
        for row in conn.execute(
            "SELECT t.account_id, a.channel_id, t.needs_reconnect, t.synced_at, t.error, "
            "(SELECT count(*) FROM videos v WHERE v.account_id = t.account_id "
            "AND v.removed_at IS NULL) AS videos FROM tiktok_connections t "
            "JOIN accounts a ON a.id = t.account_id WHERE t.user_id = viewflare_user_id()"
        )
    }


# --- Refresh -----------------------------------------------------------------------------

_ACTIVE = (
    "SELECT t.*, a.channel_id FROM tiktok_connections t "
    "JOIN accounts a ON a.id = t.account_id JOIN channels c ON c.id = a.channel_id "
    "WHERE t.user_id = viewflare_user_id() AND NOT t.needs_reconnect "
    "AND a.archived_at IS NULL AND c.archived_at IS NULL "
    "ORDER BY t.account_id"
)


def is_due(conn: Connection, settings: Settings, now: datetime) -> bool:
    if not configured(settings) or not switch.network_on(conn, "tiktok"):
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
    if not configured(settings):
        return []
    errors: list[str] = []
    with _lock:  # one at a time: a refresh token can only be used once
        for row in conn.execute(_ACTIVE).fetchall():
            if account_id not in (None, row["account_id"]):
                continue
            if not switch.network_on(conn, "tiktok"):  # also when turned off mid-run
                break
            try:
                _sync_account(conn, settings, row)
                continue
            except _Gone:
                continue
            except VaultError:
                error, reconnect = RECONNECT, True
            except TikTokError as exc:
                reconnect = exc.needs_reconnect
                if reconnect:
                    error = RECONNECT
                elif exc.rate_limited:
                    error = SLOW_DOWN
                else:
                    error = str(exc)
            except Exception as exc:  # one odd account must not stop the others
                log.error("TikTok refresh failed (%s)", type(exc).__name__)
                error = f"Unexpected error ({type(exc).__name__}). See the ViewFlare logs."
                reconnect = False
            with transaction(conn):
                conn.execute(
                    "UPDATE tiktok_connections SET error = %s, needs_reconnect = %s "
                    "WHERE account_id = %s AND connected_at = %s",
                    (error, reconnect, row["account_id"], row["connected_at"]),
                )
            errors.append(error)
    return errors


def _renew(conn: Connection, settings: Settings, row: Row) -> str:
    """A new access token, saved at once with the refresh token that now replaces the old one."""
    vault = Vault(settings.secret_key)
    if row["refresh_expires_at"] <= _now():
        raise TikTokError("The TikTok sign-in expired.", code="invalid_grant")
    tokens = tiktok_api.refresh(
        settings.tiktok_client_key,
        settings.tiktok_client_secret,
        vault.decrypt(row["refresh_token"]),
    )
    now = _now()
    with transaction(conn):
        saved = conn.execute(
            "UPDATE tiktok_connections SET access_token = %s, refresh_token = %s, "
            "access_expires_at = %s, refresh_expires_at = %s, scope = %s "
            "WHERE account_id = %s AND refresh_token = %s",
            (
                vault.encrypt(tokens.access_token),
                vault.encrypt(tokens.refresh_token),
                now + tokens.expires_in,
                now + tokens.refresh_expires_in,
                tokens.scope or row["scope"],
                row["account_id"],
                row["refresh_token"],
            ),
        ).rowcount
    if not saved:
        # Disconnected or erased meanwhile: these new tokens must not stay alive at TikTok.
        with transaction(conn):
            pending = revocations.queue(
                conn,
                settings.secret_key,
                "tiktok",
                tokens.open_id,
                vault.encrypt(tokens.refresh_token),
                vault.encrypt(tokens.access_token),
                now + tokens.expires_in,
            )
        revocations.attempt(conn, settings, [pending])
        raise _Gone
    return tokens.access_token


def _sync_account(conn: Connection, settings: Settings, row: Row) -> None:
    account_id, channel_id = row["account_id"], row["channel_id"]
    if not features.is_enabled(conn, channel_id, "video_stats"):
        return
    renewed = row["access_expires_at"] - _now() <= RENEW_EARLY_SECONDS
    token = (
        _renew(conn, settings, row)
        if renewed
        else Vault(settings.secret_key).decrypt(row["access_token"])
    )
    try:
        videos = tiktok_api.list_videos(token)
    except TikTokError as exc:
        if renewed or exc.code != "access_token_invalid":
            raise
        videos = tiktok_api.list_videos(_renew(conn, settings, row))  # ended early
    now = datetime.now(UTC).replace(microsecond=0)
    _store(conn, account_id, videos, now, features.is_enabled(conn, channel_id, "stats_history"))
    with transaction(conn):
        conn.execute(
            "UPDATE tiktok_connections SET synced_at = %s, error = NULL "
            "WHERE account_id = %s AND connected_at = %s",
            (_iso(now), account_id, row["connected_at"]),
        )


def _store(
    conn: Connection,
    account_id: int,
    videos: list[tiktok_api.Video],
    now: datetime,
    keep_history: bool,
) -> None:
    synced_at = _iso(now)
    with transaction(conn):
        conn.executemany(
            "INSERT INTO videos (account_id, platform_id, media_type, title, published_at, "
            "thumbnail_url, duration_seconds, views, likes, comments, shares, synced_at) "
            "VALUES (%s, %s, 'video', %s, %s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (account_id, platform_id) DO UPDATE SET title = excluded.title, "
            "published_at = excluded.published_at, thumbnail_url = excluded.thumbnail_url, "
            "duration_seconds = excluded.duration_seconds, views = excluded.views, "
            "likes = excluded.likes, comments = excluded.comments, shares = excluded.shares, "
            "synced_at = excluded.synced_at, removed_at = NULL",
            [
                (
                    account_id,
                    v.video_id,
                    v.title,
                    v.published_at,
                    v.thumbnail_url,
                    v.duration_seconds,
                    v.views,
                    v.likes,
                    v.comments,
                    v.shares,
                    synced_at,
                )
                for v in videos
            ],
        )
        conn.execute(
            "UPDATE videos SET removed_at = coalesce(removed_at, %s) WHERE account_id = %s "
            "AND platform_id <> ALL(%s::text[])",
            (synced_at, account_id, [v.video_id for v in videos]),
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
