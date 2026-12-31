"""What is turned off: channels from the side menu, networks from Settings.

A channel that is off keeps being synced, and keeps its figures, comments and emails. It gets
no verdict, advice, to do item or alert, and is left out of the Overview and of comparisons
between channels. Everything that draws a conclusion asks here which channels those are.

A network that is off is another matter: it is not used at all. It is never called, and its
accounts are hidden everywhere but in Settings. Nothing is deleted. Everything that calls a
network or lists its figures asks `network_on` first. A choice is one row of `app_settings`,
there while the network is off.
"""

from __future__ import annotations

from viewflare.core import limits
from viewflare.core.db import Connection, lock, transaction


def off_channels(conn: Connection) -> set[int]:
    """IDs of the channels that are off."""
    return {
        row["id"]
        for row in conn.execute(
            "SELECT id FROM channels WHERE user_id = viewflare_user_id() AND off_at IS NOT NULL"
        )
    }


def set_on(conn: Connection, channel_id: int, on: bool) -> None:
    """Turn a channel on or off. Runs in the caller's transaction."""
    conn.execute(
        "UPDATE channels SET off_at = CASE WHEN %s THEN NULL "
        "ELSE coalesce(off_at, date_trunc('second', now())) END WHERE user_id = "
        "viewflare_user_id() AND id = %s",
        (on, channel_id),
    )


NETWORKS = ("youtube", "instagram", "tiktok")
LABELS = {"youtube": "YouTube", "tiktok": "TikTok", "instagram": "Instagram"}
_KEY = "network_off."
# The refresh job of each network, made due again when the network comes back.
_JOBS = {"youtube": "videos", "instagram": "instagram", "tiktok": "tiktok"}


def off_networks(conn: Connection) -> set[str]:
    rows = conn.execute(
        "SELECT key FROM app_settings WHERE user_id = viewflare_user_id() AND key LIKE %s",
        (f"{_KEY}%",),
    )
    return {row["key"].removeprefix(_KEY) for row in rows}


def network_on(conn: Connection, network: str) -> bool:
    return network not in off_networks(conn)


def switchable(conn: Connection) -> list[str]:
    """The networks Settings offers. TikTok has no way to be added in the app yet, so its
    switch only shows once there is a TikTok account to hide."""
    tiktok = conn.execute(
        "SELECT 1 FROM accounts WHERE user_id = viewflare_user_id() AND platform = 'tiktok'"
    ).fetchone()
    return [n for n in NETWORKS if n != "tiktok" or tiktok or n in off_networks(conn)]


def network_states(conn: Connection) -> list[dict]:
    """Each network Settings offers, and whether it is on."""
    off = off_networks(conn)
    return [{"id": n, "on": n not in off} for n in switchable(conn)]


def set_network(conn: Connection, network: str, on: bool) -> bool:
    """Turn a network on or off. False when it is the last one on: that one stays."""
    with transaction(conn):
        lock(conn, f"networks:{conn.user_id}")  # two switches at once must not turn everything off
        off = off_networks(conn)
        if on:
            if network in off:
                conn.execute(
                    "DELETE FROM app_settings WHERE user_id = viewflare_user_id() AND key = %s",
                    (_KEY + network,),
                )
                # Read it again at the next tick, rather than show old figures as today's. Not
                # for a guest who has just been read: switching off and on would skip the wait
                # of the Refresh button.
                wait = None if limits.of_user(conn) is None else limits.REFRESH_EVERY
                conn.execute(
                    "DELETE FROM job_runs WHERE user_id = viewflare_user_id() AND job = %s "
                    "AND (%s::interval IS NULL OR started_at < now() - %s::interval)",
                    (_JOBS[network], wait, wait),
                )
        elif network not in off:
            if not set(switchable(conn)) - off - {network}:
                return False
            conn.execute(
                "INSERT INTO app_settings (key, value, updated_at) "
                "VALUES (%s, '1', date_trunc('second', now()))",
                (_KEY + network,),
            )
    return True


def avatar_sql(conn: Connection, column: str = "avatar_url") -> str:
    """A channel's picture as a query reads it. It is loaded from YouTube by the browser, so
    none while YouTube is off."""
    return column if network_on(conn, "youtube") else f"NULL AS {column.rsplit('.', 1)[-1]}"


def hidden_channels(conn: Connection) -> set[int]:
    """IDs of the channels that have accounts, all of them on networks that are off."""
    off = off_networks(conn)
    networks: dict[int, set[str]] = {}
    for row in conn.execute(
        "SELECT channel_id, platform FROM accounts "
        "WHERE user_id = viewflare_user_id() AND channel_id IS NOT NULL AND archived_at IS NULL"
    ):
        networks.setdefault(row["channel_id"], set()).add(row["platform"])
    return {channel for channel, used in networks.items() if used <= off}
