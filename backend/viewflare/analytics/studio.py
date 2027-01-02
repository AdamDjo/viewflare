"""Studio metrics: connect a YouTube account to Google, then fetch click-through rate,
average view duration and subscribers gained for each of its videos.

Google tokens are encrypted before they reach the database. Data arrives with Google's
delay of one to two days, and the click-through rate only from the day of the connection
(the Reporting API builds its daily reports from then on).
"""

from __future__ import annotations

import csv
import io
import logging
import math
from datetime import UTC, datetime, timedelta

from viewflare.channels import connections, revocations
from viewflare.core import erasures, features, limits, reporting, switch
from viewflare.core.config import Settings
from viewflare.core.db import Connection, Row, another_user_has, lock, transaction
from viewflare.core.vault import Vault, VaultError
from viewflare.platforms import google, youtube

# Studio figures move once a day: sync a connection at most every few hours.
SYNC_EVERY = timedelta(hours=6)
# Private figures of a withdrawn access are erased after this long, unless connected again.
WITHDRAWN_KEPT_FOR = timedelta(days=7)
STATE_MAX_AGE_SECONDS = 600
# Sign-ins waiting for Google's reply; more than this means something is spamming the button.
MAX_PENDING_STATES = 20
# Refresh an access token a little early, so it never expires mid-run.
EXPIRY_MARGIN_SECONDS = 120
# Yield to other channels after a few downloads. The next turn resumes from the cursor.
MAX_REPORTS_PER_SYNC = 4

log = logging.getLogger(__name__)


class StudioError(RuntimeError):
    """A connection problem the user can read; never holds a token or a secret."""

    def __init__(self, message: str, code: str = "failed"):
        super().__init__(message)
        self.code = code


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _require_configured(settings: Settings, conn: Connection | None = None) -> Vault:
    """The vault of Google's tokens. Only the owner of the install is told how to set it up."""
    if not settings.google_configured:
        if conn is None or connections.is_owner(conn):
            raise StudioError(
                "Google sign-in is not set up. Set up Google in Settings, under Connections."
            )
        raise StudioError("Google sign-in is not set up on this ViewFlare.")
    return Vault(settings.secret_key)


def youtube_account(conn: Connection, channel_id: int) -> Row | None:
    """The active YouTube account of a channel, once it is known by its platform ID."""
    return conn.execute(
        "SELECT accounts.id, accounts.platform_id FROM accounts "
        "JOIN channels ON channels.id = accounts.channel_id "
        "WHERE accounts.channel_id = %s AND accounts.platform = 'youtube' "
        "AND accounts.platform_id IS NOT NULL AND accounts.archived_at IS NULL "
        "AND channels.archived_at IS NULL AND accounts.user_id = viewflare_user_id() "
        "ORDER BY accounts.id LIMIT 1",
        (channel_id,),
    ).fetchone()


# Never part of a state made by `google.new_state`.
_INTO = "~"


# --- Connecting --------------------------------------------------------------------------


def _new_state(
    conn: Connection,
    settings: Settings,
    account_id: int | None,
    intent: str,
    into: int | None = None,
) -> str:
    """Remember a one-time state (and PKCE verifier) and return Google's sign-in URL.

    `into` is the channel a "new" sign-in adds to. It travels at the end of the state, which
    is only accepted exactly as it was stored.
    """
    state, verifier = google.new_state()
    if into is not None:
        state = f"{state}{_INTO}{into}"
    now = int(_now().timestamp())
    with transaction(conn):
        conn.execute(
            "DELETE FROM google_oauth_states WHERE user_id = viewflare_user_id() "
            "AND created_at < %s",
            (now - STATE_MAX_AGE_SECONDS,),
        )
        conn.execute(
            "DELETE FROM google_oauth_states WHERE user_id = viewflare_user_id() "
            "AND state NOT IN (SELECT state FROM google_oauth_states "
            "WHERE user_id = viewflare_user_id() ORDER BY created_at DESC LIMIT %s)",
            (MAX_PENDING_STATES - 1,),
        )
        conn.execute(
            "INSERT INTO google_oauth_states (state, account_id, intent, code_verifier, "
            "created_at) VALUES (%s, %s, %s, %s, %s)",
            (state, account_id, intent, verifier, now),
        )
    # A channel that turned real revenue on asks for it again, so reconnecting keeps it.
    revenue = intent == "revenue" or bool(
        conn.execute("SELECT 1 FROM revenue_access WHERE account_id = %s", (account_id,)).fetchone()
    )
    return google.authorization_url(
        settings.google_client_id, settings.google_redirect_uri, state, verifier, revenue=revenue
    )


def begin_connect(conn: Connection, settings: Settings, channel_id: int) -> str:
    """Sign-in URL to connect the channel's YouTube account, or to add the one picked on
    Google's screen to a channel that has none."""
    _require_configured(settings, conn)
    account = youtube_account(conn, channel_id)
    if account is None:
        open_channel = conn.execute(
            "SELECT 1 FROM channels WHERE user_id = viewflare_user_id() AND id = %s "
            "AND archived_at IS NULL",
            (channel_id,),
        ).fetchone()
        if open_channel is None:
            raise StudioError("Restore this channel first.")
        return _new_state(conn, settings, None, "new", into=channel_id)
    return _new_state(conn, settings, account["id"], "account")


def begin_revenue(conn: Connection, settings: Settings, channel_id: int) -> str:
    """Sign-in URL that adds read-only revenue access to a connected channel."""
    _require_configured(settings, conn)
    account = youtube_account(conn, channel_id)
    if (
        account is None
        or not conn.execute(
            "SELECT 1 FROM google_connections WHERE account_id = %s", (account["id"],)
        ).fetchone()
    ):
        raise StudioError("Connect Google to this channel first.")
    return _new_state(conn, settings, account["id"], "revenue")


def begin_connect_new(conn: Connection, settings: Settings) -> str:
    """Sign-in URL to add the YouTube channel the user picks on Google's screen."""
    _require_configured(settings, conn)
    return _new_state(conn, settings, None, "new")


def revenue_state(conn: Connection, state: str) -> Row | None:
    """The account and channel of a pending revenue sign-in; None for any other sign-in."""
    return conn.execute(
        "SELECT accounts.id, accounts.channel_id FROM google_oauth_states s "
        "JOIN accounts ON accounts.id = s.account_id "
        "WHERE s.user_id = viewflare_user_id() AND s.state = %s AND s.intent = 'revenue'",
        (state,),
    ).fetchone()


def drop_state(conn: Connection, state: str) -> None:
    """Forget a sign-in that will not be finished."""
    with transaction(conn):
        conn.execute(
            "DELETE FROM google_oauth_states WHERE user_id = viewflare_user_id() AND state = %s",
            (state,),
        )


def finish_connect(
    conn: Connection, settings: Settings, state: str, code: str
) -> tuple[str, int | None]:
    """Handle Google's reply: check the state, exchange the code, store the tokens.

    Returns what happened, as a word for the page, and the channel it happened to when one was
    added or given an account: `connected` (an existing account), `added` (a new channel),
    `linked` (an account added to a channel), or `archived` (connected, but its channel is
    archived).
    Raises StudioError whose `code` tells the page what to say.
    """
    vault = _require_configured(settings)
    now = int(_now().timestamp())
    with transaction(conn):  # single use, and atomic: two callbacks can't both take the same state
        row = conn.execute(
            "DELETE FROM google_oauth_states WHERE user_id = viewflare_user_id() AND state = %s "
            "RETURNING account_id, intent, code_verifier, created_at",
            (state,),
        ).fetchone()
    if row is None or now - row["created_at"] > STATE_MAX_AGE_SECONDS:
        raise StudioError("This sign-in link expired. Start again.", "expired")
    account = None
    if row["intent"] in ("account", "revenue"):
        account = conn.execute(
            "SELECT id, platform_id FROM accounts WHERE user_id = viewflare_user_id() "
            "AND id = %s AND archived_at IS NULL",
            (row["account_id"],),
        ).fetchone()
        if account is None:
            raise StudioError("This account no longer exists.", "failed")
    if row["intent"] == "revenue":
        _finish_revenue(conn, settings, vault, account, code, row["code_verifier"])
        return "connected", None
    picked = None
    try:
        tokens = google.exchange_code(
            settings.google_client_id,
            settings.google_client_secret,
            settings.google_redirect_uri,
            code,
            row["code_verifier"],
        )
        if not google.has_required_scopes(tokens.scope) or not tokens.refresh_token:
            _revoke(conn, tokens.refresh_token or tokens.access_token)
            raise StudioError(
                "Google did not give both read-only permissions. Connect again and keep "
                "every box ticked.",
                "denied",
            )
        try:
            owned = picked = None
            if account is not None:
                owned = google.own_channel_id(tokens.access_token)
            else:
                picked = google.own_channel(tokens.access_token)
        except google.GoogleError:
            _revoke(conn, tokens.refresh_token)
            raise
    except google.GoogleError as exc:
        raise StudioError(str(exc)) from exc
    if account is not None and owned != account["platform_id"]:
        _revoke(conn, tokens.refresh_token, owned)  # not kept for the wrong channel
        raise StudioError(
            "This Google account is not the owner of that YouTube channel. Pick the right "
            "account, or the brand account of the channel, then connect again.",
            "wrong_channel",
        )
    if account is None and picked is None:
        _revoke(conn, tokens.refresh_token)
        raise StudioError("This Google account has no YouTube channel.", "no_channel")
    into = state.partition(_INTO)[2]
    try:
        outcome, channel_id = _save_connection(conn, vault, now, tokens, account, picked, into)
    except limits.Reached as exc:
        _revoke(conn, tokens.refresh_token)  # not kept: there is no place for the channel
        raise StudioError(exc.message, "limit") from exc
    return outcome, channel_id


def _save_connection(
    conn: Connection,
    vault: Vault,
    now: int,
    tokens: google.Tokens,
    account: Row | None,
    picked: dict | None,
    into: str,
) -> tuple[str, int | None]:
    """Store a Google sign-in, with the channel it adds if it adds one, within the user's
    limit of channels."""
    outcome, channel_id = "connected", None
    with limits.channel_slots(conn):  # the channel (if new) and its connection together
        if account is None and into:
            channel_id = int(into)
            account_id, outcome = _account_into(conn, channel_id, youtube.channel_from_item(picked))
        elif account is None:
            account_id, outcome = _account_for_pick(conn, youtube.channel_from_item(picked))
            channel_id = conn.execute(
                "SELECT channel_id FROM accounts WHERE user_id = viewflare_user_id() AND id = %s",
                (account_id,),
            ).fetchone()["channel_id"]
        else:
            account_id = account["id"]
        conn.execute(
            "INSERT INTO google_connections (account_id, refresh_token, access_token, "
            "access_expires_at, scope, first_sync_at) VALUES (%s, %s, %s, %s, %s, now()) "
            "ON CONFLICT (account_id) DO UPDATE SET refresh_token = excluded.refresh_token, "
            "access_token = excluded.access_token, access_expires_at = excluded.access_expires_at, "
            "scope = excluded.scope, needs_reconnect = false, withdrawn_at = NULL, "
            "studio_error = NULL, first_sync_at = now(), first_sync_error = NULL, "
            "studio_synced_at = NULL, "
            "connected_at = date_trunc('second', now())",
            (
                account_id,
                vault.encrypt(tokens.refresh_token),
                vault.encrypt(tokens.access_token),
                now + tokens.expires_in,
                tokens.scope,
            ),
        )
        conn.execute("UPDATE accounts SET comments_stopped = false WHERE id = %s", (account_id,))
    return outcome, channel_id


def _finish_revenue(
    conn: Connection,
    settings: Settings,
    vault: Vault,
    account: Row,
    code: str,
    verifier: str,
) -> None:
    """Add revenue access to a connection that works. Anything short of that leaves it as it
    was. No token is ever revoked here: Google would drop the whole grant, the working
    connection with it.
    """
    try:
        tokens = google.exchange_code(
            settings.google_client_id,
            settings.google_client_secret,
            settings.google_redirect_uri,
            code,
            verifier,
        )
        if (
            not google.has_required_scopes(tokens.scope)
            or not google.has_revenue_scope(tokens.scope)
            or not tokens.refresh_token
        ):
            raise StudioError("Google did not give the revenue permission.", "declined")
        owned = google.own_channel_id(tokens.access_token)
    except google.GoogleError as exc:
        raise StudioError(str(exc)) from exc
    if owned != account["platform_id"]:
        raise StudioError("This Google account is not the owner of the channel.", "wrong_channel")
    with transaction(conn):  # the sync state of the other figures is kept
        updated = conn.execute(
            "UPDATE google_connections SET refresh_token = %s, access_token = %s, "
            "access_expires_at = %s, scope = %s, needs_reconnect = false, withdrawn_at = NULL, "
            "studio_error = NULL, revenue_sync_at = now() "
            "WHERE account_id = %s AND user_id = viewflare_user_id()",
            (
                vault.encrypt(tokens.refresh_token),
                vault.encrypt(tokens.access_token),
                int(_now().timestamp()) + tokens.expires_in,
                tokens.scope,
                account["id"],
            ),
        ).rowcount
        if not updated:
            raise StudioError("This channel is no longer connected.")
        conn.execute(
            "INSERT INTO revenue_access (account_id) VALUES (%s) ON CONFLICT DO NOTHING",
            (account["id"],),
        )


def _account_for_pick(conn: Connection, picked: youtube.YouTubeChannel) -> tuple[int, str]:
    """The account for a channel picked on Google, by platform ID, never by name.

    A known account is reused (its history stays; an archived one is not restored), and a
    new channel is created only when the ID is unknown. Returns (account ID, outcome word).
    """
    existing = conn.execute(
        "SELECT accounts.id, accounts.channel_id, accounts.archived_at, "
        "channels.archived_at AS channel_archived FROM accounts "
        "LEFT JOIN channels ON channels.id = accounts.channel_id "
        "WHERE accounts.user_id = viewflare_user_id() AND accounts.platform = 'youtube' "
        "AND accounts.platform_id = %s",
        (picked.channel_id,),
    ).fetchone()
    if existing is not None and existing["channel_id"] is not None:
        archived = existing["archived_at"] or existing["channel_archived"]
        return existing["id"], "archived" if archived else "connected"
    url = (
        f"https://www.youtube.com/{picked.handle}"
        if picked.handle
        else f"https://www.youtube.com/channel/{picked.channel_id}"
    )
    channel_id = conn.execute(
        "INSERT INTO channels (name, description, avatar_url, banner_url) VALUES (%s, %s, "
        "%s, %s) RETURNING id",
        (
            (picked.title or picked.handle or "YouTube channel")[:100],
            picked.description,
            picked.avatar_url,
            picked.banner_url,
        ),
    ).fetchone()[0]
    if existing is not None:  # a known account that belongs to no channel: take it back
        conn.execute(
            "UPDATE accounts SET channel_id = %s, handle = %s, url = %s, archived_at = NULL "
            "WHERE id = %s",
            (channel_id, picked.handle, url, existing["id"]),
        )
        return existing["id"], "added"
    account_id = conn.execute(
        "INSERT INTO accounts (channel_id, platform, platform_id, handle, url) "
        "VALUES (%s, 'youtube', %s, %s, %s) RETURNING id",
        (channel_id, picked.channel_id, picked.handle, url),
    ).fetchone()[0]
    return account_id, "added"


def _account_into(
    conn: Connection, channel_id: int, picked: youtube.YouTubeChannel
) -> tuple[int, str]:
    """The account for a channel picked on Google, added to an existing channel.

    Refusals do not revoke the sign-in: Google would drop the whole grant, and with it the
    connection the other channel may be using. Returns (account ID, outcome word).
    """
    channel = conn.execute(
        "SELECT 1 FROM channels WHERE user_id = viewflare_user_id() AND id = %s "
        "AND archived_at IS NULL",
        (channel_id,),
    ).fetchone()
    if channel is None:
        raise StudioError("This channel no longer exists.", "failed")
    existing = conn.execute(
        "SELECT id, channel_id, archived_at FROM accounts "
        "WHERE user_id = viewflare_user_id() AND platform = 'youtube' AND platform_id = %s",
        (picked.channel_id,),
    ).fetchone()
    if existing is not None and existing["channel_id"] == channel_id:
        return existing["id"], "archived" if existing["archived_at"] else "linked"
    if existing is not None and existing["channel_id"] is not None:
        raise StudioError("This YouTube channel already belongs to another channel.", "taken")
    if youtube_account(conn, channel_id) is not None:
        raise StudioError("This channel already has a YouTube account.", "has_youtube")
    handle = picked.handle
    url = (
        f"https://www.youtube.com/{handle}"
        if handle
        else f"https://www.youtube.com/channel/{picked.channel_id}"
    )
    fill_channel(conn, channel_id, picked)
    if existing is not None:  # a known account that belongs to no channel: take it back
        conn.execute(
            "UPDATE accounts SET channel_id = %s, handle = %s, url = %s, archived_at = NULL "
            "WHERE id = %s",
            (channel_id, handle, url, existing["id"]),
        )
        return existing["id"], "linked"
    account_id = conn.execute(
        "INSERT INTO accounts (channel_id, platform, platform_id, handle, url) "
        "VALUES (%s, 'youtube', %s, %s, %s) RETURNING id",
        (channel_id, picked.channel_id, handle, url),
    ).fetchone()[0]
    return account_id, "linked"


def fill_channel(conn: Connection, channel_id: int, found: youtube.YouTubeChannel) -> None:
    """Give a channel the description and pictures YouTube has, where it has none."""
    conn.execute(
        "UPDATE channels SET description = coalesce(description, %s), "
        "avatar_url = coalesce(avatar_url, %s), banner_url = coalesce(banner_url, %s) "
        "WHERE id = %s",
        (found.description, found.avatar_url, found.banner_url, channel_id),
    )


def _revoke(conn: Connection, token: str, channel: str | None = None) -> None:
    """Ask Google to forget a sign-in, unless another user may be using it: Google drops the
    whole grant. Without `channel`, any Google connection of theirs counts."""
    query = (
        "SELECT 1 FROM google_connections c JOIN accounts a ON a.id = c.account_id "
        "WHERE c.user_id = viewflare_user_id()"
    )
    if channel is not None:
        query += " AND a.platform_id = %s"
    if not another_user_has(conn, query, () if channel is None else (channel,)):
        google.revoke(token)


def _note_withdrawal(conn: Connection, row: Row, exc: google.GoogleError) -> None:
    """Start the 7 days when Google says the sign-in itself is gone. Nothing else starts
    them: neither a network that fails nor a refused access token."""
    if exc.code != "invalid_grant":
        return
    with transaction(conn):
        # Not over a connection made again meanwhile: its token is another.
        conn.execute(
            "UPDATE google_connections SET needs_reconnect = true, "
            "withdrawn_at = coalesce(withdrawn_at, %s) "
            "WHERE account_id = %s AND refresh_token = %s AND user_id = viewflare_user_id()",
            (_iso(_now()), row["account_id"], row["refresh_token"]),
        )


def confirm_withdrawals(conn: Connection, settings: Settings, *, everyone: bool = False) -> None:
    """Ask Google whether access was withdrawn: it is only known by asking for a new access
    token. It asks about the connections already refused or, with `everyone`, about all of
    them: an archived channel is never synced, and would otherwise never be found out."""
    if not switch.network_on(conn, "youtube") or not settings.google_configured:
        return
    vault = Vault(settings.secret_key)
    for row in conn.execute(
        "SELECT account_id, refresh_token FROM google_connections "
        "WHERE user_id = viewflare_user_id() AND (needs_reconnect OR %s) "
        "AND withdrawn_at IS NULL ORDER BY account_id",
        (everyone,),
    ).fetchall():
        try:
            google.refresh(
                settings.google_client_id,
                settings.google_client_secret,
                vault.decrypt(row["refresh_token"]),
            )
        except google.GoogleError as exc:
            _note_withdrawal(conn, row, exc)
        except VaultError:  # it cannot be asked
            continue


def erase_withdrawn(conn: Connection, now: datetime) -> None:
    """Erase what was read through a sign-in withdrawn 7 days ago or more, as disconnecting
    does. Nothing is revoked: Google already has."""
    with transaction(conn):
        gone = conn.execute(
            "DELETE FROM google_connections WHERE user_id = viewflare_user_id() "
            "AND withdrawn_at <= %s RETURNING account_id",
            (now - WITHDRAWN_KEPT_FOR,),
        ).fetchall()
        for row in gone:
            _erase_figures(conn, row["account_id"])
            erasures.record(conn, "figures", "erased", now)


def disconnect(conn: Connection, settings: Settings, channel_id: int) -> None:
    """Forget the Google connection of a channel: revoke the token, delete what it fetched."""
    account = youtube_account(conn, channel_id)
    if account is None:
        return
    pending = []
    with transaction(conn):
        row = conn.execute(
            "DELETE FROM google_connections WHERE user_id = viewflare_user_id() "
            "AND account_id = %s RETURNING refresh_token",
            (account["id"],),
        ).fetchone()
        if row is None:
            return
        if settings.secret_key:
            pending.append(
                revocations.queue(
                    conn,
                    settings.secret_key,
                    "youtube",
                    account["platform_id"],
                    row["refresh_token"],
                )
            )
        _erase_figures(conn, account["id"])
    revocations.attempt(conn, settings, pending)


def _erase_figures(conn: Connection, account_id: int) -> None:
    """Delete the private figures read through a connection that is being removed, in the
    caller's transaction. The tables of the other figures follow the connection itself."""
    conn.execute("DELETE FROM video_reach_days WHERE account_id = %s", (account_id,))
    conn.execute(
        "DELETE FROM video_studio_stats WHERE video_id IN "
        "(SELECT id FROM videos WHERE account_id = %s)",
        (account_id,),
    )
    # First, so a comments refresh that is running waits, then stores nothing.
    conn.execute(
        "UPDATE accounts SET comments_stopped = true, comments_synced_at = NULL, "
        "comments_error = NULL WHERE id = %s",
        (account_id,),
    )
    conn.execute(
        "UPDATE videos SET format = NULL, comments_read = NULL, comments_read_at = NULL "
        "WHERE account_id = %s",
        (account_id,),
    )
    for table in (
        "revenue_access",
        "revenue_days",
        "money_syncs",
        "scheduled_videos",
        "schedule_syncs",
        # Public comments, but who is waiting for an answer is the owner's business.
        "comments_to_answer",
    ):
        conn.execute(f"DELETE FROM {table} WHERE account_id = %s", (account_id,))


def still_connected(conn: Connection, account_id: int) -> bool:
    """Whether the account is still connected, to ask inside the transaction that stores what
    Google sent: a disconnection made meanwhile then stays erased. It waits for the write."""
    return bool(
        conn.execute(
            "SELECT 1 FROM google_connections WHERE user_id = viewflare_user_id() "
            "AND account_id = %s FOR KEY SHARE",
            (account_id,),
        ).fetchone()
    )


def next_figures_erasure(conn: Connection) -> str | None:
    """When the first private figures of this user are due to be erased, if any are."""
    row = conn.execute(
        "SELECT min(withdrawn_at) AS since FROM google_connections "
        "WHERE user_id = viewflare_user_id()"
    ).fetchone()
    return _erase_on(row["since"])


def _erase_on(withdrawn_at: str | None) -> str | None:
    if withdrawn_at is None:
        return None
    return _iso(datetime.fromisoformat(withdrawn_at) + WITHDRAWN_KEPT_FOR)


def connection_states(conn: Connection) -> dict[int, dict]:
    """What the pages show about each connection, by account ID. Never any token."""
    return {
        row["account_id"]: {
            "connected": True,
            "needs_reconnect": bool(row["needs_reconnect"]),
            "error": row["studio_error"],
            "sync_pending": row["first_sync_at"] is not None and not row["needs_reconnect"],
            "sync_error": row["first_sync_error"],
            "reporting_pending": row["reporting_again_at"] is not None
            and not row["needs_reconnect"]
            and row["reporting_error"] is None,
            "reporting_error": row["reporting_error"],
            "synced_at": row["studio_synced_at"],
            "erase_on": _erase_on(row["withdrawn_at"]),
        }
        for row in conn.execute(
            "SELECT account_id, needs_reconnect, withdrawn_at, studio_error, studio_synced_at, "
            "first_sync_at, first_sync_error, reporting_again_at, reporting_error "
            "FROM google_connections WHERE user_id = viewflare_user_id()"
        )
    }


# --- Syncing -----------------------------------------------------------------------------


def _access_token(conn: Connection, settings: Settings, vault: Vault, row) -> str:
    """A valid access token, refreshed with the refresh token when it is about to expire."""
    now = int(_now().timestamp())
    if row["access_token"] and (row["access_expires_at"] or 0) > now + EXPIRY_MARGIN_SECONDS:
        return vault.decrypt(row["access_token"])
    try:
        tokens = google.refresh(
            settings.google_client_id,
            settings.google_client_secret,
            vault.decrypt(row["refresh_token"]),
        )
    except google.GoogleError as exc:
        if exc.needs_reconnect:
            with transaction(conn):
                conn.execute(
                    "UPDATE google_connections SET needs_reconnect = true, access_token = NULL, "
                    "studio_error = %s WHERE account_id = %s AND refresh_token = %s "
                    "AND user_id = viewflare_user_id()",
                    (
                        "Google no longer accepts this connection. Connect again.",
                        row["account_id"],
                        row["refresh_token"],
                    ),
                )
            _note_withdrawal(conn, row, exc)
        raise
    with transaction(conn):
        conn.execute(
            "UPDATE google_connections SET access_token = %s, access_expires_at = %s, "
            "refresh_token = coalesce(%s, refresh_token) WHERE account_id = %s",
            (
                vault.encrypt(tokens.access_token),
                now + tokens.expires_in,
                vault.encrypt(tokens.refresh_token) if tokens.refresh_token else None,
                row["account_id"],
            ),
        )
    return tokens.access_token


def _ratio_clicks(rows: list[dict]) -> tuple[list[tuple[str, str, int, float]], int]:
    """Parse the reach CSV into (video, day, impressions, clicks).

    Google documents the rate as a percentage; if no value in the file is above 1, the file
    holds ratios (0.05 = 5%). Either way the rate is returned as a ratio.
    """
    values = []
    for row in rows:
        try:
            values.append(
                (
                    row["video_id"],
                    row["date"],
                    int(row["video_thumbnail_impressions"]),
                    float(row["video_thumbnail_impressions_ctr"]),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    scale = 100.0 if any(rate > 1 for *_, rate in values) else 1.0
    return [(v, d, n, n * rate / scale) for v, d, n, rate in values], len(values)


def _store_reach(conn: Connection, account_id: int, csv_text: str) -> None:
    parsed, _ = _ratio_clicks(list(csv.DictReader(io.StringIO(csv_text))))
    days = [
        (account_id, video, day, impressions, clicks) for video, day, impressions, clicks in parsed
    ]
    with transaction(conn):
        if not still_connected(conn, account_id):
            return
        conn.executemany(
            "INSERT INTO video_reach_days "
            "(account_id, video_platform_id, day, impressions, clicks) "
            "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (account_id, video_platform_id, day) "
            "DO UPDATE SET impressions = excluded.impressions, clicks = excluded.clicks",
            days,
        )


def _sync_reach(conn: Connection, token: str, row) -> bool:
    job_id = row["reporting_job_id"]
    if not job_id:
        job_id = google.ensure_reach_job(token)
        with transaction(conn):
            conn.execute(
                "UPDATE google_connections SET reporting_job_id = %s WHERE account_id = %s",
                (job_id, row["account_id"]),
            )
    newest = row["reach_after"]
    reports = google.list_reach_reports(token, job_id, row["reach_after"])
    if reports is None:
        conn.execute(
            "UPDATE google_connections SET reporting_job_id = NULL, reach_after = NULL "
            "WHERE user_id = viewflare_user_id() AND account_id = %s",
            (row["account_id"],),
        )
        return True
    for report in reports[:MAX_REPORTS_PER_SYNC]:
        _store_reach(conn, row["account_id"], google.download_report(token, report["downloadUrl"]))
        newest = max(newest or "", report.get("createTime", ""))
        with transaction(conn):
            conn.execute(
                "UPDATE google_connections SET reach_after = %s WHERE account_id = %s",
                (newest, row["account_id"]),
            )
    return len(reports) > MAX_REPORTS_PER_SYNC


def _source_rows(csv_text: str) -> dict[tuple[str, str, str], tuple[int, float]]:
    """Parse the report by source into (day, video, source) -> (impressions, clicks).

    The report has one row per device, operating system and source detail too, so rows are
    summed. A malformed row is skipped; a file without the expected columns is an error.
    """
    reader = csv.DictReader(io.StringIO(csv_text))
    expected = {
        "date",
        "video_id",
        "traffic_source_type",
        "video_thumbnail_impressions",
        "video_thumbnail_impressions_ctr",
    }
    if not expected <= set(reader.fieldnames or ()):
        raise google.GoogleError("The reach report by source does not have the expected columns.")
    values = []
    for row in reader:
        try:
            day, video, source = row["date"], row["video_id"], row["traffic_source_type"]
            impressions = int(row["video_thumbnail_impressions"])
            rate = float(row["video_thumbnail_impressions_ctr"] or ("" if impressions else 0))
        except (TypeError, ValueError):
            continue
        if day and video and source and impressions >= 0 and math.isfinite(rate) and rate >= 0:
            values.append((day, video, source, impressions, rate))
    # Google sends ratios; should a file hold percentages, one value is above 1 (see above).
    scale = 100.0 if any(rate > 1 for *_, rate in values) else 1.0
    totals: dict[tuple[str, str, str], tuple[int, float]] = {}
    for day, video, source, impressions, rate in values:
        shown, clicked = totals.get((day, video, source), (0, 0.0))
        totals[day, video, source] = (shown + impressions, clicked + impressions * rate / scale)
    return totals


def _store_source_reach(conn: Connection, account_id: int, csv_text: str) -> None:
    """Replace the days the report covers, so a report read twice or corrected counts once."""
    totals = _source_rows(csv_text)
    with transaction(conn):
        lock(conn, f"reach_source_days:{account_id}")  # a manual and a scheduled sync may overlap
        conn.executemany(
            "DELETE FROM video_reach_source_days WHERE account_id = %s AND day = %s",
            [(account_id, day) for day in {day for day, _, _ in totals}],
        )
        conn.executemany(
            "INSERT INTO video_reach_source_days "
            "(account_id, day, video_platform_id, source, impressions, clicks) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            [(account_id, *key, *figures) for key, figures in totals.items()],
        )


def _sync_source_reach(conn: Connection, token: str, account_id: int) -> bool:
    """Fetch impressions and clicks by traffic source, through their own reporting job.

    A failure is kept on that job and never stops the other figures, except a connection
    Google no longer accepts, which the caller handles like anywhere else.
    """
    with transaction(conn):
        conn.execute(
            "INSERT INTO reach_source_jobs (account_id) VALUES (%s) ON CONFLICT DO NOTHING",
            (account_id,),
        )
    job = conn.execute(
        "SELECT job_id, reach_after FROM reach_source_jobs WHERE account_id = %s", (account_id,)
    ).fetchone()

    def keep(column: str, value: str | None) -> None:
        with transaction(conn):
            conn.execute(
                f"UPDATE reach_source_jobs SET {column} = %s WHERE account_id = %s",
                (value, account_id),
            )

    try:
        job_id = job["job_id"]
        if not job_id:
            job_id = google.ensure_reach_job(token, google.REACH_SOURCE_REPORT)
            keep("job_id", job_id)
        reports = google.list_reach_reports(token, job_id, job["reach_after"])
        if reports is None:
            conn.execute(
                "UPDATE reach_source_jobs SET job_id = NULL, reach_after = NULL, error = NULL "
                "WHERE user_id = viewflare_user_id() AND account_id = %s",
                (account_id,),
            )
            return True
        for report in reports[:MAX_REPORTS_PER_SYNC]:
            csv_text = google.download_report(token, report["downloadUrl"])
            _store_source_reach(conn, account_id, csv_text)
            keep("reach_after", report.get("createTime") or job["reach_after"])
    except reporting.Deferred:
        raise
    except google.GoogleError as exc:
        if exc.needs_reconnect or exc.status == 403:
            raise
        log.warning("Reach by traffic source failed: %s", exc)
        keep("error", str(exc))
    except Exception as exc:  # the overall figures must not depend on this report
        log.exception("Reach by traffic source failed")
        keep("error", f"Unexpected error ({type(exc).__name__}). See the ViewFlare logs.")
    else:
        keep("error", None)
        return len(reports) > MAX_REPORTS_PER_SYNC
    return False


def _write_stats(conn: Connection, account_id: int, analytics: dict | None) -> None:
    """Merge Analytics figures and the reach days into one row per video."""
    reach = {
        row["video_platform_id"]: row
        for row in conn.execute(
            "SELECT video_platform_id, sum(impressions) AS impressions, sum(clicks) AS clicks "
            "FROM video_reach_days WHERE account_id = %s GROUP BY video_platform_id",
            (account_id,),
        )
    }
    now = _iso(_now())
    rows = []
    for video in conn.execute(
        "SELECT v.id, v.platform_id, s.avg_view_seconds, s.subscribers_gained, "
        "s.avg_view_percentage FROM videos v LEFT JOIN video_studio_stats s ON s.video_id = v.id "
        "WHERE v.user_id = viewflare_user_id() AND v.account_id = %s AND v.removed_at IS NULL",
        (account_id,),
    ):
        if analytics is None:  # a Reporting retry must keep the last Analytics figures
            duration, gained, percentage = (
                video["avg_view_seconds"],
                video["subscribers_gained"],
                video["avg_view_percentage"],
            )
        else:
            duration, gained, percentage = analytics.get(video["platform_id"], (None, None, None))
        shown = reach.get(video["platform_id"])
        impressions = int(shown["impressions"]) if shown and shown["impressions"] else None
        ctr = shown["clicks"] / shown["impressions"] if impressions else None
        if duration is None and gained is None and percentage is None and impressions is None:
            continue  # Google has nothing yet for this video
        rows.append((video["id"], ctr, impressions, duration, percentage, gained, now))
    with transaction(conn):
        if not still_connected(conn, account_id):
            return
        conn.executemany(
            "INSERT INTO video_studio_stats (video_id, ctr, impressions, avg_view_seconds, "
            "avg_view_percentage, subscribers_gained, updated_at) VALUES (%s, %s, %s, %s, "
            "%s, %s, %s) "
            "ON CONFLICT (video_id) DO UPDATE SET ctr = excluded.ctr, "
            "impressions = excluded.impressions, avg_view_seconds = excluded.avg_view_seconds, "
            "avg_view_percentage = excluded.avg_view_percentage, "
            "subscribers_gained = excluded.subscribers_gained, updated_at = excluded.updated_at",
            rows,
        )


def sync_account(conn: Connection, settings: Settings, account_id: int) -> None:
    """Fetch the Studio metrics of one connected account. Raises google.GoogleError."""
    vault = _require_configured(settings)
    row = conn.execute(
        "SELECT * FROM google_connections WHERE account_id = %s", (account_id,)
    ).fetchone()
    if row is None:
        return
    token = _access_token(conn, settings, vault, row)
    videos = conn.execute(
        "SELECT platform_id, published_at FROM videos WHERE account_id = %s AND removed_at IS NULL",
        (account_id,),
    ).fetchall()
    analytics: dict = {}
    if videos:
        # Google's newest data is a day or two old: ask up to yesterday, never the future.
        end = (_now() - timedelta(days=1)).date().isoformat()
        start = min(min(v["published_at"][:10] for v in videos), end)
        analytics = google.fetch_analytics(token, [v["platform_id"] for v in videos], start, end)
    retry = row["reporting_again_at"]
    if retry is not None and datetime.fromisoformat(retry) > _now():
        _write_stats(conn, account_id, analytics)
    else:
        _sync_reporting(conn, token, row, analytics)


def _sync_reporting(conn: Connection, token: str, row: Row, analytics: dict | None = None) -> None:
    account_id = row["account_id"]
    # A worker stopped during downloads must resume even if some report cursors advanced.
    conn.execute(
        "UPDATE google_connections SET reporting_again_at = %s "
        "WHERE user_id = viewflare_user_id() AND account_id = %s",
        (_now(), account_id),
    )
    again = error = None
    try:
        with reporting.shared_budget(conn):
            more_reach = _sync_reach(conn, token, row)
            more_sources = _sync_source_reach(conn, token, account_id)
        if more_reach or more_sources:
            again = _now() + reporting.WINDOW
    except reporting.Deferred as exc:
        again = exc.until
    except google.GoogleError as exc:
        if exc.needs_reconnect:
            raise
        log.warning("YouTube Reporting sync failed: %s", exc)
        error = (
            "Google refused access to reach reports. Check that the YouTube Reporting API "
            "is enabled for your Google project."
            if exc.status == 403
            else "YouTube reach reports are temporarily unavailable. ViewFlare will try again."
        )
        again = _now() + SYNC_EVERY
    with transaction(conn):
        _write_stats(conn, account_id, analytics)
        conn.execute(
            "UPDATE google_connections SET reporting_again_at = %s, reporting_error = %s "
            "WHERE user_id = viewflare_user_id() AND account_id = %s",
            (again, error, account_id),
        )


def retry_reporting(conn: Connection, settings: Settings, now: datetime) -> None:
    """Continue a Reporting batch without rereading Analytics or the video library."""
    off = features.disabled_channels(conn, "studio_metrics")
    rows = conn.execute(
        "SELECT g.*, a.channel_id FROM google_connections g JOIN accounts a ON a.id = g.account_id "
        "JOIN channels c ON c.id = a.channel_id "
        "WHERE g.user_id = viewflare_user_id() AND NOT g.needs_reconnect "
        "AND a.archived_at IS NULL AND c.archived_at IS NULL AND g.reporting_again_at <= %s "
        "ORDER BY g.reporting_again_at, g.account_id",
        (now,),
    ).fetchall()
    for row in rows:
        if row["channel_id"] in off:
            continue
        try:
            token = _access_token(conn, settings, _require_configured(settings), row)
            _sync_reporting(conn, token, row)
        except (google.GoogleError, VaultError) as exc:
            conn.execute(
                "UPDATE google_connections SET reporting_again_at = %s, "
                "needs_reconnect = needs_reconnect OR %s "
                "WHERE user_id = viewflare_user_id() AND account_id = %s",
                (
                    now + SYNC_EVERY,
                    isinstance(exc, google.GoogleError) and exc.needs_reconnect,
                    row["account_id"],
                ),
            )


def sync_all(
    conn: Connection, settings: Settings, *, force: bool = False, account_id: int | None = None
) -> list[str]:
    """Sync every connected, active account whose channel keeps "Studio metrics" on.

    Returns the error messages of the accounts that failed; the others go on. Without
    `force`, an account synced less than SYNC_EVERY ago is left alone.
    """
    if not switch.network_on(conn, "youtube"):
        return []
    if not settings.google_configured:
        return []
    off = features.disabled_channels(conn, "studio_metrics")
    errors: list[str] = []
    due_before = _iso(_now() - SYNC_EVERY)
    for row in conn.execute(
        "SELECT accounts.id, accounts.channel_id, g.studio_synced_at, g.needs_reconnect "
        "FROM google_connections g JOIN accounts ON accounts.id = g.account_id "
        "JOIN channels ON channels.id = accounts.channel_id "
        "WHERE accounts.user_id = viewflare_user_id() AND accounts.archived_at IS NULL "
        "AND channels.archived_at IS NULL AND (%s::bigint IS NULL OR accounts.id = %s) "
        "ORDER BY accounts.id",
        (account_id, account_id),
    ).fetchall():
        if row["channel_id"] in off or row["needs_reconnect"]:
            continue
        if not force and row["studio_synced_at"] and row["studio_synced_at"] > due_before:
            continue
        try:
            sync_account(conn, settings, row["id"])
        except (google.GoogleError, VaultError, StudioError) as exc:
            message = str(exc)
            if isinstance(exc, google.GoogleError) and exc.needs_reconnect:
                # A dead sign-in is already flagged, on the very token Google refused: not
                # over a connection made again meanwhile.
                if exc.code != "invalid_grant":
                    with transaction(conn):
                        conn.execute(
                            "UPDATE google_connections SET needs_reconnect = true "
                            "WHERE account_id = %s AND user_id = viewflare_user_id()",
                            (row["id"],),
                        )
                message = "Google no longer accepts this connection. Connect again."
        except Exception as exc:  # one account must never stop the others
            log.exception("Studio sync failed")
            message = f"Unexpected error ({type(exc).__name__}). See the ViewFlare logs."
        else:
            with transaction(conn):
                conn.execute(
                    "UPDATE google_connections SET studio_synced_at = %s, studio_error = NULL "
                    "WHERE account_id = %s",
                    (_iso(_now()), row["id"]),
                )
            continue
        with transaction(conn):
            conn.execute(
                "UPDATE google_connections SET studio_error = %s WHERE account_id = %s",
                (message, row["id"]),
            )
        errors.append(message)
    return errors
