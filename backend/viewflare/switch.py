"""Channels turned off from the side menu.

A channel that is off keeps being synced, and keeps its figures, comments and emails. It gets
no verdict, advice, to do item or alert, and is left out of the Overview and of comparisons
between channels. Everything that draws a conclusion asks here which channels those are.
"""

from __future__ import annotations

import sqlite3


def off_channels(conn: sqlite3.Connection) -> set[int]:
    """IDs of the channels that are off."""
    return {row["id"] for row in conn.execute("SELECT id FROM channels WHERE off_at IS NOT NULL")}


def set_on(conn: sqlite3.Connection, channel_id: int, on: bool) -> None:
    """Turn a channel on or off. Runs in the caller's transaction."""
    conn.execute(
        "UPDATE channels SET off_at = CASE WHEN ? THEN NULL "
        "ELSE coalesce(off_at, datetime('now')) END WHERE id = ?",
        (on, channel_id),
    )
