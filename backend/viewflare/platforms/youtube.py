"""YouTube Data API v3: public channel and video details (read-only, one quota unit per call)."""

from __future__ import annotations

import http.client
import json
import re
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from viewflare.core import deadline
from viewflare.platforms.errors import public_reason
from viewflare.platforms.links import YOUTUBE_HANDLE, YOUTUBE_ID, YouTubeRef

API_URL = "https://www.googleapis.com/youtube/v3/channels"
TIMEOUT_SECONDS = 10

_LOOKUP_PARAM = {YOUTUBE_ID: "id", YOUTUBE_HANDLE: "forHandle"}


class YouTubeError(RuntimeError):
    """The YouTube API could not be reached, or refused the request."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status  # the HTTP status YouTube answered with, if any


@dataclass(frozen=True)
class YouTubeChannel:
    channel_id: str
    title: str
    description: str
    handle: str | None
    avatar_url: str | None
    banner_url: str | None


def get_json(url: str, api_key: str) -> dict:
    """GET `url` and decode its JSON body. Replaced in tests.

    The key goes in a header, never in the URL, so it stays out of proxy and server logs.
    Error messages never include the URL or the key.
    """
    request = Request(url, headers={"Accept": "application/json", "X-Goog-Api-Key": api_key})
    deadline.check()
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return json.load(response)
    except HTTPError as exc:
        try:
            reason = json.load(exc)["error"]["message"]
        except Exception:
            reason = exc.reason
        raise YouTubeError(
            f"YouTube API error {exc.code}: {public_reason(reason)}", exc.code
        ) from None
    except (URLError, OSError, http.client.HTTPException) as exc:
        raise YouTubeError(f"Can't reach the YouTube API ({type(exc).__name__}).") from None
    except ValueError:
        raise YouTubeError("The YouTube API sent a reply that is not JSON.") from None


# A channel that always exists: Google's own developer channel. Asking for its ID only costs
# one quota unit, and only works with a key that is valid and allowed to use the YouTube API.
TEST_CHANNEL_ID = "UC_x5XG1OV2P6uZZ5FSM9Ttw"


def check_key(api_key: str) -> None:
    """One cheap call to see whether a YouTube Data API key works. Raises YouTubeError.

    The messages are plain and never hold the key.
    """
    try:
        data = get_json(f"{API_URL}?{urlencode({'part': 'id', 'id': TEST_CHANNEL_ID})}", api_key)
    except YouTubeError as exc:
        if exc.status == 400:
            raise YouTubeError(
                "Google does not accept this key. Check that you copied all of it.", 400
            ) from None
        if exc.status == 403:
            raise YouTubeError(
                "This key is not allowed to use YouTube. Do step 1 again, or remove the "
                "restrictions of the key.",
                403,
            ) from None
        raise
    if not data.get("items"):
        raise YouTubeError("YouTube answered, but not as expected. Try again later.")


def fetch_channel(ref: YouTubeRef, api_key: str) -> YouTubeChannel | None:
    """Look up a channel's public details. None when no channel matches the link."""
    params = {
        "part": "snippet,brandingSettings",
        _LOOKUP_PARAM.get(ref.kind, "forUsername"): ref.value,
    }
    data = get_json(f"{API_URL}?{urlencode(params)}", api_key)
    items = data.get("items") or []
    if not items:
        return None

    return channel_from_item(items[0])


def channel_from_item(item: dict) -> YouTubeChannel:
    """A channel as `channels.list` returns it (parts snippet and brandingSettings)."""
    snippet = item.get("snippet", {})
    thumbnails = snippet.get("thumbnails", {})
    avatar = next(
        (thumbnails[size]["url"] for size in ("high", "medium", "default") if size in thumbnails),
        None,
    )
    banner = item.get("brandingSettings", {}).get("image", {}).get("bannerExternalUrl")
    return YouTubeChannel(
        channel_id=item["id"],
        title=snippet.get("title", ""),
        description=snippet.get("description", ""),
        handle=snippet.get("customUrl"),
        avatar_url=avatar,
        banner_url=banner,
    )


# Videos: one quota unit per call, with up to 50 IDs or 50 uploads per call.
# search.list is never used: it costs 100 units per call.
PLAYLIST_ITEMS_URL = "https://www.googleapis.com/youtube/v3/playlistItems"
VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"
PAGE_SIZE = 50


@dataclass(frozen=True)
class YouTubeVideo:
    video_id: str
    title: str
    published_at: str
    thumbnail_url: str | None
    duration_seconds: int | None
    # None when the creator hides the count (likes) or turned comments off.
    views: int | None
    likes: int | None
    comments: int | None


def _count(stats: dict, name: str) -> int | None:
    value = stats.get(name)
    return int(value) if value is not None else None


_DURATION = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?")


def parse_duration(text: str | None) -> int | None:
    """Seconds in an ISO 8601 duration such as PT1H2M3S. None when missing or unreadable."""
    match = _DURATION.fullmatch(text or "")
    if not text or match is None:
        return None
    days, hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return ((days * 24 + hours) * 60 + minutes) * 60 + seconds


def thumbnail(snippet: dict) -> str | None:
    thumbnails = snippet.get("thumbnails", {})
    return next(
        (thumbnails[size]["url"] for size in ("medium", "high", "default") if size in thumbnails),
        None,
    )


@dataclass(frozen=True)
class ChannelStats:
    """What a refresh needs of a channel: where its uploads are, and its public subscriber
    count, None when hidden."""

    uploads: str | None
    subscribers: int | None


def fetch_channels(channel_ids: list[str], api_key: str) -> dict[str, ChannelStats]:
    """Up to 50 channels in one call, by ID. A channel that no longer exists is left out."""
    params = {
        "part": "contentDetails,statistics",
        "id": ",".join(channel_ids),
        "maxResults": PAGE_SIZE,
    }
    found = {}
    for item in get_json(f"{API_URL}?{urlencode(params)}", api_key).get("items") or []:
        stats = item.get("statistics", {})
        hidden = stats.get("hiddenSubscriberCount")
        found[item["id"]] = ChannelStats(
            uploads=item.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads"),
            subscribers=None if hidden else _count(stats, "subscriberCount"),
        )
    return found


def fetch_uploads_page(
    playlist_id: str, api_key: str, page_token: str | None = None
) -> tuple[list[str], str | None]:
    """Up to 50 video IDs of an uploads playlist, newest first, and the next page's token."""
    params = {"part": "contentDetails", "playlistId": playlist_id, "maxResults": PAGE_SIZE}
    if page_token:
        params["pageToken"] = page_token
    try:
        page = get_json(f"{PLAYLIST_ITEMS_URL}?{urlencode(params)}", api_key)
    except YouTubeError as exc:
        # A channel that never uploaded has no uploads playlist yet.
        if exc.status == 404 and not page_token:
            return [], None
        raise
    ids = [
        item["contentDetails"]["videoId"]
        for item in page.get("items") or []
        if item.get("contentDetails", {}).get("videoId")
    ]
    return ids, page.get("nextPageToken")


def fetch_videos(video_ids: list[str], api_key: str) -> dict[str, YouTubeVideo]:
    """Up to 50 videos in one call, with their public stats, by ID. A private or deleted video,
    or one not released yet, is left out."""
    params = {
        "part": "snippet,statistics,contentDetails",
        "id": ",".join(video_ids),
        "maxResults": PAGE_SIZE,
    }
    found = {}
    for item in get_json(f"{VIDEOS_URL}?{urlencode(params)}", api_key).get("items") or []:
        snippet = item.get("snippet", {})
        stats = item.get("statistics", {})
        if not snippet.get("publishedAt"):
            continue
        found[item["id"]] = YouTubeVideo(
            video_id=item["id"],
            title=snippet.get("title", ""),
            published_at=snippet["publishedAt"],
            thumbnail_url=thumbnail(snippet),
            duration_seconds=parse_duration(item.get("contentDetails", {}).get("duration")),
            views=_count(stats, "viewCount"),
            likes=_count(stats, "likeCount"),
            comments=_count(stats, "commentCount"),
        )
    return found


# Comments: one quota unit per call. A video costs one call (its newest threads, one page).
COMMENT_THREADS_URL = "https://www.googleapis.com/youtube/v3/commentThreads"
COMMENT_PAGE_SIZE = 100
MAX_COMMENT_CHARS = 500


@dataclass(frozen=True)
class CommentThread:
    """A top-level comment and what the API tells about the replies under it."""

    comment_id: str
    author: str
    author_channel_id: str | None
    text: str
    published_at: str
    likes: int
    reply_total: int
    # Channel IDs of the replies the API sent along; it may send only some of them.
    reply_authors: tuple[str | None, ...]


def fetch_comment_threads(video_id: str, api_key: str) -> list[CommentThread]:
    """The newest comment threads of a video: one page, one quota unit. Read-only.

    Comments turned off, or a video that is gone, give an empty list.
    """
    params = {
        "part": "snippet,replies",
        "videoId": video_id,
        "order": "time",
        "textFormat": "plainText",
        "maxResults": COMMENT_PAGE_SIZE,
    }
    try:
        data = get_json(f"{COMMENT_THREADS_URL}?{urlencode(params)}", api_key)
    except YouTubeError as exc:
        if exc.status == 404 or (exc.status == 403 and "disabled comments" in str(exc).lower()):
            return []
        raise
    threads = []
    for item in data.get("items") or []:
        top = item.get("snippet", {}).get("topLevelComment", {})
        snippet = top.get("snippet", {})
        if not top.get("id") or not snippet.get("publishedAt"):
            continue
        replies = item.get("replies", {}).get("comments") or []
        threads.append(
            CommentThread(
                comment_id=top["id"],
                author=snippet.get("authorDisplayName", ""),
                author_channel_id=(snippet.get("authorChannelId") or {}).get("value"),
                text=(snippet.get("textDisplay") or "")[:MAX_COMMENT_CHARS],
                published_at=snippet["publishedAt"],
                likes=int(snippet.get("likeCount") or 0),
                reply_total=int(item.get("snippet", {}).get("totalReplyCount") or 0),
                reply_authors=tuple(
                    ((reply.get("snippet", {}).get("authorChannelId")) or {}).get("value")
                    for reply in replies
                ),
            )
        )
    return threads
