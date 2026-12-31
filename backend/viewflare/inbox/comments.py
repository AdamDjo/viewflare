"""Comments to answer: the comments of recent videos that the channel owner has not replied
to, questions first. Read-only: ViewFlare only fetches and links to YouTube, it never replies.

Quota: one unit per video (the newest page of comment threads). Only the newest videos
that have comments are looked at (`videos.COMMENTED_VIDEOS`), and each is read again only when
its comment count changed, or once a day: a comment deleted while another was added leaves the
count as it was.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from viewflare.content import videos, youtube_reader
from viewflare.core import features, limits, switch
from viewflare.core.db import Connection, Row, lock, transaction
from viewflare.platforms import youtube

FEATURE = "comments_to_answer"

# A comment is a question if it holds a question mark, or opens with a question word.
_QUESTION_MARKS = ("?", "？", "¿", "؟")
_QUESTION_WORDS = frozenset(
    {
        # English
        *("how", "why", "what", "when", "where", "which", "who", "can", "could", "should"),
        *("would", "is", "are", "do", "does", "did", "will"),
        # French
        *("comment", "pourquoi", "quand", "où", "quel", "quelle", "quels", "quelles", "qui"),
        *("que", "quoi", "est-ce", "peut", "peux", "puis-je"),
        # Spanish and German
        *("cómo", "cuándo", "dónde", "wie", "warum", "was", "wann", "wo"),
    }
)
_FIRST_WORD = re.compile(r"[\w'’-]+", re.UNICODE)


def is_question(text: str) -> bool:
    if any(mark in text for mark in _QUESTION_MARKS):
        return True
    first = _FIRST_WORD.search(text.lower())
    return first is not None and first.group(0) in _QUESTION_WORDS


def comment_url(video_platform_id: str) -> str:
    """The comments of the video in YouTube Studio, where the creator can reply."""
    return f"https://studio.youtube.com/video/{video_platform_id}/comments"


def needs_answer(thread: youtube.CommentThread, owner_id: str) -> bool:
    """No reply from the owner, and not a comment by the owner.

    The API may send only some of the replies of a long thread: when some are missing the
    owner may have answered in them, so the thread is left out rather than shown wrongly.
    """
    if thread.author_channel_id == owner_id or owner_id in thread.reply_authors:
        return False
    return thread.reply_total <= len(thread.reply_authors)


def _store(
    conn: Connection,
    account_id: int,
    fetched: dict[str, list[youtube.CommentThread]],
    window: list[Row],
) -> None:
    """Replace the stored comments of the fetched videos, note the count each had, and drop
    those of videos that left the window. One transaction. Nothing is stored if YouTube was
    disconnected meanwhile."""
    with transaction(conn):
        lock(conn, f"comments:{account_id}")  # a manual and a scheduled sync may overlap
        if not conn.execute(
            "SELECT 1 FROM accounts WHERE user_id = viewflare_user_id() AND id = %s "
            "AND NOT comments_stopped FOR SHARE",
            (account_id,),
        ).fetchone():
            return
        for video_id, threads in fetched.items():
            conn.execute(
                "DELETE FROM comments_to_answer WHERE account_id = %s AND video_platform_id = %s",
                (account_id, video_id),
            )
            conn.executemany(
                "INSERT INTO comments_to_answer (account_id, comment_id, video_platform_id, "
                "author, text, published_at, likes, is_question) VALUES (%s, %s, %s, %s, %s, "
                "%s, %s, %s)",
                [
                    (
                        account_id,
                        t.comment_id,
                        video_id,
                        t.author,
                        t.text,
                        t.published_at,
                        t.likes,
                        is_question(t.text),
                    )
                    for t in threads
                ],
            )
        followed = [video["platform_id"] for video in window]
        if followed:  # with no comment anywhere, what is stored stays
            conn.execute(
                "DELETE FROM comments_to_answer WHERE account_id = %s "
                "AND video_platform_id <> ALL(%s::text[])",
                (account_id, followed),
            )
            # Their comments are gone: back in the window, they are read again.
            conn.execute(
                "UPDATE videos SET comments_read = NULL, comments_read_at = NULL "
                "WHERE account_id = %s AND platform_id <> ALL(%s::text[]) "
                "AND comments_read IS NOT NULL",
                (account_id, followed),
            )
        conn.executemany(
            "UPDATE videos SET comments_read = %s, comments_read_at = date_trunc('second', now()) "
            "WHERE account_id = %s AND platform_id = %s",
            [
                (video["comments"], account_id, video["platform_id"])
                for video in window
                if video["platform_id"] in fetched
            ],
        )


def _changed(video: Row, now: datetime) -> bool:
    """Whether the comments of a video may differ from the last reading of them."""
    if video["comments"] != video["comments_read"]:
        return True
    return now - datetime.fromisoformat(video["comments_read_at"]) >= videos.DAILY


def sync_account(conn: Connection, account: Row, reader: youtube_reader.Reader) -> None:
    """Fetch and store the comments to answer of one YouTube account.

    Raises youtube.YouTubeError (QuotaExceeded included) when a fetch fails; the error is
    kept on the account, what was fetched is stored and the other comments stay.
    """
    window = videos.comment_window(conn, account["id"])
    now = datetime.now(UTC)
    due = [video["platform_id"] for video in window if _changed(video, now)]
    fetched: dict[str, list[youtube.CommentThread]] = {}
    message, waits = None, False
    for video_id in due:
        if waits := limits.paused(conn):
            break
        videos.charge(conn, 1)
        try:
            threads = reader.comment_threads(video_id)
        except youtube.YouTubeError as exc:
            if not (waits := limits.hidden(conn, str(exc))):
                message = str(exc)
            break
        fetched[video_id] = [t for t in threads if needs_answer(t, account["platform_id"])]
    _store(conn, account["id"], fetched, window)
    if waits:  # the rest is read another day: neither an error nor a full reading
        return
    with transaction(conn):
        conn.execute(
            "UPDATE accounts SET comments_synced_at = coalesce(%s, comments_synced_at), "
            "comments_error = %s WHERE id = %s AND NOT comments_stopped",
            (None if message else now.strftime("%Y-%m-%dT%H:%M:%SZ"), message, account["id"]),
        )
    if message:
        raise youtube.YouTubeError(message)


def sync_all(
    conn: Connection,
    api_key: str,
    budget: int = videos.REFRESH_BUDGET,
    shared: youtube_reader.Reader | None = None,
) -> list[str]:
    """Refresh the comments of every active YouTube account whose channel has the feature on.

    Returns the error of each account that failed; the others go on.
    """
    if not switch.network_on(conn, "youtube"):
        return []
    reader = shared or videos.reader(conn, api_key, budget)
    off = features.disabled_channels(conn, FEATURE)
    accounts = conn.execute(
        "SELECT accounts.id, accounts.channel_id, accounts.platform_id FROM accounts "
        "JOIN channels ON channels.id = accounts.channel_id "
        "WHERE accounts.user_id = viewflare_user_id() AND accounts.platform = 'youtube' "
        "AND accounts.platform_id IS NOT NULL AND NOT accounts.comments_stopped "
        "AND accounts.archived_at IS NULL AND channels.archived_at IS NULL "
        "ORDER BY accounts.id"
    ).fetchall()
    errors: list[str] = []
    for account in accounts:
        if account["channel_id"] in off:
            continue
        try:
            sync_account(conn, account, reader)
        except youtube.YouTubeError as exc:
            errors.append(str(exc))
    return errors


def counts(
    conn: Connection, channel_id: int | None = None, skip: set[int] = frozenset()
) -> tuple[int, int]:
    """(comments to answer, of which questions) over the channels that have the feature on,
    or over one of them. `skip` leaves channels out, which the Inbox never does."""
    if not switch.network_on(conn, "youtube"):
        return 0, 0
    off = features.disabled_channels(conn, FEATURE) | skip
    marks = ",".join(["%s"] * len(off))
    row = conn.execute(
        "SELECT count(*) AS total, count(*) FILTER (WHERE c.is_question) AS questions "
        "FROM comments_to_answer c JOIN accounts ON accounts.id = c.account_id "
        "JOIN channels ON channels.id = accounts.channel_id "
        "WHERE accounts.user_id = viewflare_user_id() AND accounts.archived_at IS NULL "
        "AND channels.archived_at IS NULL "
        + (f"AND accounts.channel_id NOT IN ({marks}) " if off else "")
        + ("AND accounts.channel_id = %s" if channel_id is not None else ""),
        [*off, *([channel_id] if channel_id is not None else [])],
    ).fetchone()
    return row["total"], row["questions"]


def waiting(conn: Connection) -> int | None:
    """Comments to answer for the menu; None while no counted channel has been read."""
    if not switch.network_on(conn, "youtube"):
        return None
    off = features.disabled_channels(conn, FEATURE)
    read = conn.execute(
        "SELECT DISTINCT accounts.channel_id FROM accounts "
        "JOIN channels ON channels.id = accounts.channel_id "
        "WHERE accounts.comments_synced_at IS NOT NULL "
        "AND accounts.archived_at IS NULL AND channels.archived_at IS NULL"
    )
    if all(row["channel_id"] in off for row in read):
        return None
    return counts(conn)[0]


def list_by_channel(conn: Connection, video_id: int | None = None) -> list[dict]:
    """Every active channel with its comments to answer: questions first, then newest. With
    `video_id`, only the comments of that video are counted and listed."""
    if not switch.network_on(conn, "youtube"):
        return []
    off = features.disabled_channels(conn, FEATURE)
    channels: dict[int, dict] = {}
    for row in conn.execute(
        "SELECT channels.id, channels.name, channels.avatar_url, accounts.id AS account_id, "
        "accounts.comments_synced_at AS synced_at, accounts.comments_error AS error "
        "FROM accounts JOIN channels ON channels.id = accounts.channel_id "
        "WHERE accounts.user_id = viewflare_user_id() AND accounts.platform = 'youtube' "
        "AND accounts.platform_id IS NOT NULL "
        "AND accounts.archived_at IS NULL AND channels.archived_at IS NULL "
        "ORDER BY channels.created_at, channels.id, accounts.id"
    ):
        enabled = row["id"] not in off
        channel = channels.setdefault(
            row["id"],
            {
                "id": row["id"],
                "name": row["name"],
                "avatar_url": row["avatar_url"],
                "enabled": enabled,
                "synced_at": None,
                "error": None,
                "total": 0,
                "questions": 0,
                "comments": [],
            },
        )
        channel["synced_at"] = max(
            filter(None, [channel["synced_at"], row["synced_at"]]), default=None
        )
        channel["error"] = channel["error"] or row["error"]
        if not enabled:
            continue
        for found in conn.execute(
            "SELECT c.comment_id, c.video_platform_id, c.author, c.text, c.published_at, "
            "c.likes, c.is_question, "
            "(SELECT id FROM videos v WHERE v.account_id = c.account_id "
            "AND v.platform_id = c.video_platform_id) AS video_id, "
            "(SELECT title FROM videos v WHERE v.account_id = c.account_id "
            "AND v.platform_id = c.video_platform_id) AS video_title "
            "FROM comments_to_answer c WHERE c.account_id = %s "
            "AND (%s::bigint IS NULL OR c.video_platform_id = "
            "(SELECT platform_id FROM videos WHERE id = %s AND account_id = c.account_id)) "
            "ORDER BY c.is_question DESC, c.published_at DESC",
            (row["account_id"], video_id, video_id),
        ):
            channel["total"] += 1
            channel["questions"] += found["is_question"]
            channel["comments"].append(
                {
                    "id": found["comment_id"],
                    "network": "youtube",
                    "author": found["author"],
                    "text": found["text"],
                    "published_at": found["published_at"],
                    "likes": found["likes"],
                    "is_question": bool(found["is_question"]),
                    "video_id": found["video_id"],
                    "video_title": found["video_title"] or "",
                    "url": comment_url(found["video_platform_id"]),
                }
            )
    for channel in channels.values():  # accounts of one channel are merged: re-sort
        channel["comments"].sort(key=lambda c: c["published_at"], reverse=True)
        channel["comments"].sort(key=lambda c: not c["is_question"])  # stable: newest stay first
    return list(channels.values())
