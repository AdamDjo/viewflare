"""The daily summary, sent to the user's own Discord webhook.

Once a day, at the time set in Settings (the clock of the computer running ViewFlare), one
message lists for each channel the videos that grow, the comments to answer and the unread
emails. The same summary is shown in the app. It is built from the stored data only: it
never calls a platform.

The only request ever sent is the summary itself, to the webhook (`platforms.discord_api`).
"""

from __future__ import annotations

import dataclasses
import logging
import re
from datetime import UTC, datetime, time, timedelta

from viewflare.analytics import launch_history, launches, overview
from viewflare.content import history
from viewflare.core import features, switch
from viewflare.core.config import Settings
from viewflare.core.db import Connection, transaction
from viewflare.platforms import discord_api

FEATURE = "discord_summary"
# A summary missed by more than this (computer asleep or off) waits for the next day.
GRACE = timedelta(hours=3)
# After a failed send (network not up yet after sleep), try again this much later.
RETRY = timedelta(minutes=15)
# Discord refuses messages longer than this.
MAX_CHARS = 2000
GROWING_LIMIT = 3

TIME = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")

log = logging.getLogger(__name__)


def clean_time(text: str) -> str:
    text = text.strip()
    if not TIME.fullmatch(text):
        raise discord_api.SetupError("Enter a time such as 08:00.")
    return text


# --- The summary -------------------------------------------------------------------------


@dataclasses.dataclass
class ChannelSummary:
    id: int
    name: str
    growing: list[dict]
    launches: list[dict]
    comments: int | None
    questions: int
    emails: int | None


def build(conn: Connection, now: int) -> list[ChannelSummary]:
    """What the summary says, per active channel with the feature on. Reads the database only."""
    off = features.disabled_channels(conn, FEATURE) | switch.off_channels(conn)
    alerts = _launches(conn, now)
    no_comments = features.disabled_channels(conn, "comments_to_answer")
    no_emails = features.disabled_channels(conn, "unread_emails")
    youtube = switch.network_on(conn, "youtube")
    hidden = switch.hidden_channels(conn)
    found: list[ChannelSummary] = []
    for row in conn.execute(
        "SELECT id, name, email_alias, emails_unread FROM channels "
        "WHERE user_id = viewflare_user_id() AND archived_at IS NULL ORDER BY created_at, id"
    ):
        if row["id"] in off:
            continue
        has_alias = bool((row["email_alias"] or "").strip())
        emails = row["emails_unread"] if has_alias and row["id"] not in no_emails else None
        # Nothing to say of a channel whose networks are all off, unless an email waits.
        if row["id"] in hidden and not emails:
            continue
        found.append(
            ChannelSummary(
                id=row["id"],
                name=row["name"],
                growing=[
                    video
                    for video in _growing(conn, row["id"], now)
                    # A launch alert already speaks of that video.
                    if video["url"] not in {a["url"] for a in alerts.get(row["id"], [])}
                ],
                launches=alerts.get(row["id"], []),
                comments=None if row["id"] in no_comments or not youtube else 0,
                questions=0,
                emails=emails,
            )
        )
    by_id = {channel.id: channel for channel in found}
    for row in conn.execute(
        "SELECT accounts.channel_id, COUNT(*) AS total, COUNT(*) FILTER (WHERE "
        "c.is_question) AS questions "
        "FROM comments_to_answer c JOIN accounts ON accounts.id = c.account_id "
        "WHERE accounts.user_id = viewflare_user_id() "
        "AND accounts.archived_at IS NULL GROUP BY accounts.channel_id"
    ):
        channel = by_id.get(row["channel_id"])
        if channel is not None and channel.comments is not None:
            channel.comments = row["total"]
            channel.questions = row["questions"] or 0
    return found


def _launches(conn: Connection, now: int) -> dict[int, list[dict]]:
    """Launch alerts by channel, below usual first."""
    videos = overview._load_videos(conn, now)
    off = features.disabled_channels(conn, launches.FEATURE)
    found = launches.find(videos, now, off, launch_history.estimates(conn))
    by_channel: dict[int, list[dict]] = {}
    alerted = [video for video in videos if video.id in found]
    for video in sorted(alerted, key=lambda v: (found[v.id].above, -v.published)):
        words = launches.describe(found[video.id], video)
        by_channel.setdefault(video.channel_id, []).append(
            {
                "title": video.title,
                "url": video.url,
                "above": found[video.id].above,
                "detail": words["detail"],
                "advice": words["advice"],
            }
        )
    return by_channel


def _growing(conn: Connection, channel_id: int, now: int) -> list[dict]:
    """The videos that gained the most views in the last 24 hours, rising ones first."""
    if not switch.network_on(conn, "youtube"):
        return []
    videos = []
    for row in conn.execute(
        "SELECT videos.platform_id, videos.title, videos.views_24h, videos.rising, "
        "videos.published_at, videos.synced_at FROM videos "
        "JOIN accounts ON accounts.id = videos.account_id "
        "WHERE accounts.channel_id = %s AND accounts.platform = 'youtube' "
        "AND accounts.archived_at IS NULL AND videos.removed_at IS NULL "
        "AND videos.views_24h > 0",
        (channel_id,),
    ):
        # Numbers not updated for hours say nothing about today.
        synced = history.epoch(row["synced_at"])
        if now - synced > history.stale_after(history.epoch(row["published_at"]), synced):
            continue
        videos.append(
            {
                "title": row["title"],
                "url": f"https://www.youtube.com/watch?v={row['platform_id']}",
                "views_24h": row["views_24h"],
                "rising": bool(row["rising"]),
            }
        )
    videos.sort(key=lambda video: (not video["rising"], -video["views_24h"]))
    return videos[:GROWING_LIMIT]


def _plural(count: int, noun: str) -> str:
    return f"{count:,} {noun}{'' if count == 1 else 's'}"


def _plain(text: str) -> str:
    """A title as plain text, on one line: no Discord formatting or link in it. Mentions are
    turned off for the whole message."""
    return re.sub(r"([\\*_`~|\[\]()<])", r"\\\1", " ".join(text.split()))


def to_text(channels: list[ChannelSummary], day: datetime, note: str = "") -> str:
    """The message, in Discord's markdown, at most MAX_CHARS long. `note` goes on top."""
    lines = [note] if note else []
    lines.append(f"**ViewFlare · {day:%A} {day.day} {day:%B}**")
    if not channels:
        lines.append("No channel to report on.")
    for channel in channels:
        lines.append("")
        lines.append(f"**{_plain(channel.name)}**")
        for launch in channel.launches:
            side = "above" if launch["above"] else "below"
            lines.append(
                f"{'🚀' if launch['above'] else '⚠️'} {_plain(launch['title'])}: launching "
                f"{side} your usual videos. {launch['detail']}. {launch['advice']} "
                f"<{launch['url']}>"
            )
        for video in channel.growing:
            mark = "🔥" if video["rising"] else "📈"
            lines.append(
                f"{mark} {_plain(video['title'])}: +{video['views_24h']:,} views in 24 h "
                f"<{video['url']}>"
            )
        if channel.comments:
            questions = f" ({_plural(channel.questions, 'question')})" if channel.questions else ""
            lines.append(f"💬 {_plural(channel.comments, 'comment')} to answer{questions}")
        if channel.emails:
            lines.append(f"✉️ {_plural(channel.emails, 'unread email')}")
        if not (channel.growing or channel.launches or channel.comments or channel.emails):
            lines.append("Nothing new.")
    text = "\n".join(lines)
    if len(text) > MAX_CHARS:
        more = "\n…more in ViewFlare."
        text = text[: MAX_CHARS - len(more)].rsplit("\n", 1)[0] + more
    return text


def preview(conn: Connection, now: datetime | None = None, note: str = "") -> dict:
    """The summary as the app shows it: the same text Discord gets, plus its parts."""
    now = now or datetime.now(UTC)
    channels = build(conn, int(now.timestamp()))
    return {
        "text": to_text(channels, now.astimezone(), note),
        "channels": [dataclasses.asdict(channel) for channel in channels],
    }


# --- Sending -----------------------------------------------------------------------------

# --- The daily job -----------------------------------------------------------------------


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def is_due(conn: Connection, at: str, now: datetime | None = None) -> bool:
    """True from the set time until GRACE later, once a day; again RETRY after a failure.

    Compared on the local wall clock, so a daylight saving change neither skips the day nor
    sends twice. `now` is an aware datetime.
    """
    now = (now or datetime.now(UTC)).astimezone().replace(tzinfo=None)
    hour, minute = (int(part) for part in at.split(":"))
    scheduled = datetime.combine(now.date(), time(hour, minute))
    if not scheduled <= now < scheduled + GRACE:
        return False
    run = discord_api.last_run(conn)
    if run is None:
        return True
    started = datetime.fromisoformat(run["started_at"]).astimezone().replace(tzinfo=None)
    # A start in the future means the clock was moved back: do not wait for it.
    if started < scheduled or started > now:
        return True
    return run["ok"] is False and started + RETRY <= now


def run_once(
    conn: Connection, settings: Settings, opener: discord_api.Opener | None = None
) -> None:
    """Send today's summary and record the run like the other jobs. Silent when not set up."""
    if not settings.discord_webhook_url:
        return
    now = datetime.now(UTC)
    with transaction(conn):
        conn.execute(
            "INSERT INTO job_runs (job, started_at) VALUES (%s, %s) "
            "ON CONFLICT (user_id, job) DO UPDATE SET started_at = excluded.started_at, "
            "finished_at = NULL, ok = NULL, message = NULL",
            (discord_api.JOB, _iso(now)),
        )
    try:
        discord_api.send(settings.discord_webhook_url, preview(conn, now)["text"], opener)
        ok, message = True, "Summary sent to Discord."
    except discord_api.DiscordError as exc:
        ok, message = False, str(exc)
    except Exception as exc:  # the schedule must survive anything
        log.exception("Discord summary failed")
        ok, message = False, f"Unexpected error ({type(exc).__name__}). See the ViewFlare logs."
    with transaction(conn):
        conn.execute(
            "UPDATE job_runs SET finished_at = %s, ok = %s, message = %s WHERE user_id = "
            "viewflare_user_id() AND job = %s",
            (_iso(datetime.now(UTC)), ok, message, discord_api.JOB),
        )
