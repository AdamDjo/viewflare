"""Channels and the accounts attached to them.

Accounts are linked by platform ID, never by name: renaming or moving never loses history.
"""

from __future__ import annotations

from viewflare.analytics import studio
from viewflare.channels import instagram
from viewflare.core import features, limits, switch
from viewflare.core.db import Connection, transaction
from viewflare.platforms import youtube

# The API answers this moment as "2026-12-05 10:00:00", in UTC.
_ARCHIVED_AT = "to_char(archived_at, 'YYYY-MM-DD HH24:MI:SS') AS archived_at"


class Refused(Exception):
    """What was asked cannot be done. The message is safe to show, next to `field` if given."""

    def __init__(self, field: str | None, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.field, self.message, self.status = field, message, status


def is_email(text: str) -> bool:
    """A light check: one @, a dotted domain, no spaces. No regex, so no slow backtracking."""
    if len(text) > 254 or any(char.isspace() for char in text) or text.count("@") != 1:
        return False
    local, domain = text.split("@")
    return bool(local) and "." in domain.strip(".") and not domain.startswith(".")


def first_email(text: str | None) -> str | None:
    """The first email address written in a text (a channel description), if any."""
    for word in (text or "").split():
        word = word.strip("<>()[]{}\"',;:!?.")
        if "@" in word and is_email(word):
            return word
    return None


def require(conn: Connection, channel_id: int) -> None:
    """Refuse a channel that does not exist."""
    if (
        conn.execute(
            "SELECT 1 FROM channels WHERE user_id = viewflare_user_id() AND id = %s", (channel_id,)
        ).fetchone()
        is None
    ):
        raise Refused(None, "This channel no longer exists.", status=404)


def list_channels(
    conn: Connection, channel_id: int | None = None, *, include_archived: bool = False
) -> list[dict]:
    """Channels with their accounts, oldest first; or the one channel asked for.

    Archived channels and accounts are left out unless `include_archived` is set.
    """
    if channel_id is not None:
        where, params = "user_id = viewflare_user_id() AND id = %s", (channel_id,)
    else:
        where, params = "user_id = viewflare_user_id()", ()
        if not include_archived:
            where += " AND archived_at IS NULL"
    channels = [
        dict(row) | {"accounts": []}
        for row in conn.execute(
            f"SELECT id, name, email_alias, description, {switch.avatar_sql(conn)}, "
            f"{switch.avatar_sql(conn, 'banner_url')}, {_ARCHIVED_AT}, "
            "off_at IS NOT NULL AS off "
            f"FROM channels WHERE {where} ORDER BY created_at, id",
            params,
        )
    ]
    for channel in channels:
        channel["off"] = bool(channel["off"])
        channel["email_suggestion"] = first_email(channel["description"])
    by_id = {channel["id"]: channel for channel in channels}
    if by_id:
        connections = studio.connection_states(conn)
        instagram_states = instagram.states(conn)
        marks = ",".join(["%s"] * len(by_id))
        archived = "" if include_archived else "AND archived_at IS NULL"
        for row in conn.execute(
            f"SELECT id, channel_id, platform, platform_id, handle, url, {_ARCHIVED_AT} "
            f"FROM accounts WHERE user_id = viewflare_user_id() AND channel_id IN ({marks}) "
            f"{archived} ORDER BY platform, id",
            list(by_id),
        ):
            account = dict(row)
            account["google"] = (
                connections.get(account["id"], {"connected": False})
                if account["platform"] == "youtube"
                else None
            )
            if account["id"] in instagram_states:
                account["instagram"] = instagram_states[account["id"]]
            by_id[account.pop("channel_id")]["accounts"].append(account)
        for channel_id, states in features.enabled_for_many(conn, list(by_id)).items():
            by_id[channel_id]["features"] = states
    return channels


def _link_account(
    conn: Connection,
    channel_id: int,
    platform: str,
    *,
    platform_id: str | None,
    handle: str | None,
    url: str,
) -> None:
    """Attach an account to a channel, found by platform ID (or by handle while pending).

    An account already known but attached to no channel is reused, so its history stays.
    Adding it again also restores it if it was archived.
    """
    if platform_id is not None:
        key = "platform_id = %s", platform_id
    elif platform in ("instagram", "tiktok"):
        # A connected account has its ID by now: a pasted link still has to find it.
        key = "lower(handle) = lower(%s)", handle
    else:
        key = "platform_id IS NULL AND handle = %s", handle
    existing = conn.execute(
        "SELECT accounts.id, accounts.channel_id, channels.name, channels.archived_at "
        "FROM accounts "
        "LEFT JOIN channels ON channels.id = accounts.channel_id "
        f"WHERE accounts.user_id = viewflare_user_id() AND platform = %s AND {key[0]}",
        (platform, key[1]),
    ).fetchone()
    if existing is not None and existing["channel_id"] == channel_id:
        raise Refused(
            f"{platform}_url",
            f"This {switch.LABELS[platform]} account is archived on this channel. "
            "Restore it from the channel's menu.",
            status=409,
        )
    if existing is not None and existing["name"] is not None:
        archived = "archived " if existing["archived_at"] else ""
        raise Refused(
            f"{platform}_url",
            f"This {switch.LABELS[platform]} account already belongs to the {archived}channel "
            f"{existing['name']}.",
            status=409,
        )
    if existing is not None:
        conn.execute(
            "UPDATE accounts SET channel_id = %s, handle = %s, url = %s, archived_at = NULL "
            "WHERE id = %s",
            (channel_id, handle, url, existing["id"]),
        )
    else:
        conn.execute(
            "INSERT INTO accounts (channel_id, platform, platform_id, handle, url) "
            "VALUES (%s, %s, %s, %s, %s)",
            (channel_id, platform, platform_id, handle, url),
        )


def _link_youtube(conn: Connection, channel_id: int, found: youtube.YouTubeChannel) -> None:
    url = (
        f"https://www.youtube.com/{found.handle}"
        if found.handle
        else f"https://www.youtube.com/channel/{found.channel_id}"
    )
    _link_account(
        conn, channel_id, "youtube", platform_id=found.channel_id, handle=found.handle, url=url
    )


def create(
    conn: Connection,
    name: str,
    email_alias: str | None,
    yt: youtube.YouTubeChannel | None,
    tiktok: str | None,
    instagram_handle: str | None,
) -> dict:
    """A new channel with the accounts found at its links."""
    # One transaction: a conflict leaves nothing half-created.
    with limits.channel_slots(conn):
        channel_id = conn.execute(
            "INSERT INTO channels "
            "(name, email_alias, description, avatar_url, banner_url) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (
                name,
                email_alias,
                yt.description if yt else None,
                yt.avatar_url if yt else None,
                yt.banner_url if yt else None,
            ),
        ).fetchone()[0]
        if yt:
            _link_youtube(conn, channel_id, yt)
        if tiktok:
            _link_account(
                conn,
                channel_id,
                "tiktok",
                platform_id=None,
                handle=tiktok,
                url=f"https://www.tiktok.com/{tiktok}",
            )
        if instagram_handle:
            _link_account(
                conn,
                channel_id,
                "instagram",
                platform_id=None,
                handle=instagram_handle,
                url=f"https://www.instagram.com/{instagram_handle[1:]}/",
            )
    return list_channels(conn, channel_id)[0]


def add_youtube(conn: Connection, channel_id: int, found: youtube.YouTubeChannel) -> dict:
    """Give a channel that has no YouTube account the one found at its link."""
    with limits.channel_slots(conn):
        if studio.youtube_account(conn, channel_id) is not None:
            raise Refused("youtube_url", "This channel already has a YouTube account.", status=409)
        _link_youtube(conn, channel_id, found)
        studio.fill_channel(conn, channel_id, found)
    return list_channels(conn, channel_id, include_archived=True)[0]


def update(
    conn: Connection,
    channel_id: int,
    name: str | None,
    email_alias: str | None,
    archived: bool | None,
) -> dict:
    """Rename a channel, set its address (empty removes it), archive or restore it. None stays."""
    with limits.channel_slots(conn):
        require(conn, channel_id)
        if name is not None:
            conn.execute("UPDATE channels SET name = %s WHERE id = %s", (name, channel_id))
        if email_alias is not None:
            # A new address means a new count: drop the old one until the next check.
            conn.execute(
                "UPDATE channels SET email_alias = %s, emails_unread = NULL, "
                "emails_checked_at = NULL WHERE id = %s",
                (email_alias or None, channel_id),
            )
        if archived is not None:
            conn.execute(
                "UPDATE channels SET archived_at = "
                "CASE WHEN %s THEN coalesce(archived_at, date_trunc('second', now())) END "
                "WHERE id = %s",
                (archived, channel_id),
            )
    return list_channels(conn, channel_id, include_archived=True)[0]


def set_on(conn: Connection, channel_id: int, on: bool) -> dict:
    """Turn a channel on or off."""
    with transaction(conn):
        require(conn, channel_id)
        switch.set_on(conn, channel_id, on)
    return list_channels(conn, channel_id, include_archived=True)[0]


def set_features(conn: Connection, channel_id: int, changes: dict[str, bool]) -> dict[str, bool]:
    """Switch features on or off for a channel; returns the state of all of them."""
    with transaction(conn):
        require(conn, channel_id)
        features.set_enabled(conn, channel_id, changes)
    return features.enabled_for(conn, channel_id)


def update_account(
    conn: Connection, account_id: int, channel_id: int | None, archived: bool | None
) -> dict:
    """Move an account to another channel, or archive or restore it. None stays.

    The account row, found by its ID and keyed by (platform, platform_id), is never
    recreated, so every statistic recorded for it stays attached.
    """
    with limits.channel_slots(conn):
        if (
            conn.execute(
                "SELECT 1 FROM accounts WHERE user_id = viewflare_user_id() AND id = %s",
                (account_id,),
            ).fetchone()
            is None
        ):
            raise Refused(None, "This account no longer exists.", status=404)
        if channel_id is not None:
            target = conn.execute(
                "SELECT archived_at FROM channels WHERE user_id = viewflare_user_id() AND id = %s",
                (channel_id,),
            ).fetchone()
            if target is None:
                raise Refused("channel_id", "This channel no longer exists.", 404)
            if target["archived_at"] is not None:
                raise Refused(
                    "channel_id", "Restore this channel before moving an account to it.", 409
                )
            conn.execute(
                "UPDATE accounts SET channel_id = %s WHERE id = %s", (channel_id, account_id)
            )
        if archived is not None:
            conn.execute(
                "UPDATE accounts SET archived_at = "
                "CASE WHEN %s THEN coalesce(archived_at, date_trunc('second', now())) END "
                "WHERE id = %s",
                (archived, account_id),
            )
    row = conn.execute(
        f"SELECT id, channel_id, platform, platform_id, handle, url, {_ARCHIVED_AT} "
        "FROM accounts WHERE user_id = viewflare_user_id() AND id = %s",
        (account_id,),
    ).fetchone()
    return dict(row)
