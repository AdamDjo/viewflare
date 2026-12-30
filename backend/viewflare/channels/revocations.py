"""Telling a network to forget a sign-in, and trying again while it cannot be reached.

The request is written in the same transaction that erases the connection, then tried. What is
kept is what a retry needs (the encrypted tokens and a keyed hash of the platform account),
nothing that names the person, until it works and 7 days at the latest.

A sign-in somebody still has is never revoked: the network would drop theirs too.

Instagram offers no call to revoke a token: its token is only erased.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from datetime import UTC, datetime, timedelta

from viewflare.core import erasures
from viewflare.core.config import Settings
from viewflare.core.db import SYSTEM, Connection, Row, act_for, transaction
from viewflare.core.vault import Vault, VaultError
from viewflare.platforms import google, tiktok_api

KEEP_FOR = timedelta(days=7)
RETRY_AFTER = timedelta(hours=1)
# The network no longer knows the token: there is nothing left to revoke.
_GOOGLE_GONE = {"invalid_token", "invalid_grant"}
_TIKTOK_GONE = {"invalid_grant", "access_token_invalid"}
# The platform accounts a user has a working connection to: a refused one keeps nothing open.
_CONNECTED = {
    "youtube": "SELECT a.platform_id AS subject FROM google_connections c "
    "JOIN accounts a ON a.id = c.account_id WHERE c.user_id = viewflare_user_id() "
    "AND NOT c.needs_reconnect",
    "tiktok": "SELECT open_id AS subject FROM tiktok_connections "
    "WHERE user_id = viewflare_user_id() AND NOT needs_reconnect",
}

log = logging.getLogger(__name__)


def _subject(secret_key: str, platform: str, account: str | None) -> str:
    message = f"viewflare.revocation:{platform}:{account}".encode()
    return hmac.new(secret_key.encode(), message, hashlib.sha256).hexdigest()


def queue(
    conn: Connection,
    secret_key: str,
    platform: str,
    account: str | None,
    refresh_token: str,
    access_token: str | None = None,
    access_expires_at: int | None = None,
) -> str:
    """Remember to revoke these tokens, given as they are stored (encrypted). Call it in the
    transaction that erases the connection; returns what `attempt` takes."""
    identifier = secrets.token_hex(16)
    conn.execute(
        "INSERT INTO pending_revocations (id, platform, subject, refresh_token, access_token, "
        "access_expires_at, queued_at) VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (
            identifier,
            platform,
            _subject(secret_key, platform, account),
            refresh_token,
            access_token,
            access_expires_at,
            datetime.now(UTC).replace(microsecond=0),
        ),
    )
    return identifier


def attempt(
    conn: Connection,
    settings: Settings,
    only: list[str] | None = None,
    now: datetime | None = None,
) -> None:
    """Try the requests named in `only`, or all those due. Call it outside a transaction: the
    connection stops acting for its user meanwhile."""
    if only == []:
        return
    now = now or datetime.now(UTC)
    user = conn.user_id
    act_for(conn, SYSTEM)
    try:
        _drop_expired(conn, now)  # even without the key: 7 days is the limit
        if not settings.secret_key:
            return
        if only is None:
            rows = conn.execute(
                "SELECT * FROM pending_revocations WHERE tried_at IS NULL OR tried_at <= %s "
                "ORDER BY queued_at",
                (now - RETRY_AFTER,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM pending_revocations WHERE id = ANY(%s)", (only,)
            ).fetchall()
        for row in rows:
            try:
                _attempt_one(conn, settings, row, now)
            except Exception as exc:  # one bad entry must not stop the others; no token logged
                log.error("A revocation could not be handled (%s)", type(exc).__name__)
    finally:
        act_for(conn, SYSTEM if user is None else user)


def _drop_expired(conn: Connection, now: datetime) -> None:
    with transaction(conn):
        dropped = conn.execute(
            "DELETE FROM pending_revocations WHERE queued_at <= %s RETURNING platform",
            (now - KEEP_FOR,),
        ).fetchall()
        for row in dropped:
            log.warning("Gave up revoking a %s sign-in after 7 days", row["platform"])
            erasures.record(conn, "sign_in", "gave_up", now)


def _attempt_one(conn: Connection, settings: Settings, row: Row, now: datetime) -> None:
    moment = now.replace(microsecond=0)
    # Claimed first, so two processes never use the same token at once.
    claimed = conn.execute(
        "UPDATE pending_revocations SET tried_at = %s "
        "WHERE id = %s AND tried_at IS NOT DISTINCT FROM %s",
        (moment, row["id"], row["tried_at"]),
    ).rowcount
    if not claimed:
        return
    if _somebody_has(conn, settings, row):
        _done(conn, row)
        return
    try:
        if not _revoke(conn, settings, row):
            return  # kept for the next try
    except VaultError:  # it can never be read again, so never be revoked
        _done(conn, row, "gave_up", now)
        return
    _done(conn, row, "revoked" if row["tried_at"] else None, now)


def _done(
    conn: Connection, row: Row, outcome: str | None = None, now: datetime | None = None
) -> None:
    with transaction(conn):
        conn.execute("DELETE FROM pending_revocations WHERE id = %s", (row["id"],))
        if outcome:  # only what did not go through at once is worth a line
            erasures.record(conn, "sign_in", outcome, now)


def _somebody_has(conn: Connection, settings: Settings, row: Row) -> bool:
    users = conn.execute("SELECT id FROM users").fetchall()
    try:
        for user in users:
            act_for(conn, user["id"])
            for connected in conn.execute(_CONNECTED[row["platform"]]).fetchall():
                subject = _subject(settings.secret_key, row["platform"], connected["subject"])
                if subject == row["subject"]:
                    return True
        return False
    finally:
        act_for(conn, SYSTEM)


def _revoke(conn: Connection, settings: Settings, row: Row) -> bool:
    """Whether the sign-in is now gone at the network."""
    vault = Vault(settings.secret_key)
    if row["platform"] == "youtube":
        try:
            google.revoke_or_raise(vault.decrypt(row["refresh_token"]))
        except google.GoogleError as exc:
            return exc.code in _GOOGLE_GONE
        return True
    key, secret = settings.tiktok_client_key, settings.tiktok_client_secret
    if not key or not secret:
        return False
    try:
        now = int(datetime.now(UTC).timestamp())
        if row["access_token"] and (row["access_expires_at"] or 0) > now:
            token = vault.decrypt(row["access_token"])
        else:  # TikTok only revokes with a live access token: get one first
            tokens = tiktok_api.refresh(key, secret, vault.decrypt(row["refresh_token"]))
            token = tokens.access_token
            # The refresh token sent no longer works: the new one is kept for a retry.
            conn.execute(
                "UPDATE pending_revocations SET refresh_token = %s, access_token = %s, "
                "access_expires_at = %s WHERE id = %s",
                (
                    vault.encrypt(tokens.refresh_token),
                    vault.encrypt(token),
                    now + tokens.expires_in,
                    row["id"],
                ),
            )
        tiktok_api.revoke_or_raise(key, secret, token)
    except tiktok_api.TikTokError as exc:
        return exc.code in _TIKTOK_GONE
    return True
