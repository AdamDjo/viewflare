"""Read account links pasted by the user: which platform, and which account."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

# What a YouTube link names, in the terms of the YouTube Data API.
YOUTUBE_ID = "id"  # youtube.com/channel/UC...
YOUTUBE_HANDLE = "handle"  # youtube.com/@name
YOUTUBE_USERNAME = "username"  # youtube.com/user/name (legacy)

_HANDLE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
# YouTube handles may hold letters from any script, such as Japanese or accented ones.
_YOUTUBE_HANDLE = re.compile(r"^[\w.-]{1,100}$")
_CHANNEL_ID = re.compile(r"^UC[A-Za-z0-9_-]{22}$")


class LinkError(ValueError):
    """A link that does not point to an account on the expected platform."""


@dataclass(frozen=True)
class YouTubeRef:
    kind: str
    value: str


def _split(url: str, hosts: set[str], platform: str) -> list[str]:
    """Return the path parts of `url`, after checking it is on one of `hosts`."""
    text = url.strip()
    if "://" not in text:
        text = "https://" + text
    parts = urlsplit(text)
    host = (parts.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    if host not in hosts:
        raise LinkError(f"This is not a {platform} link: {url.strip()}")
    return [unquote(part) for part in parts.path.split("/") if part]


def parse_youtube(url: str) -> YouTubeRef:
    """Find the channel a YouTube link points to. A bare `@handle` is accepted too."""
    text = url.strip()
    path = [text] if text.startswith("@") else _split(text, {"youtube.com"}, "YouTube")

    if path and path[0].startswith("@") and _YOUTUBE_HANDLE.match(path[0][1:]):
        return YouTubeRef(YOUTUBE_HANDLE, path[0])
    if len(path) >= 2 and path[0] == "channel" and _CHANNEL_ID.match(path[1]):
        return YouTubeRef(YOUTUBE_ID, path[1])
    if len(path) >= 2 and path[0] == "user" and _HANDLE.match(path[1]):
        return YouTubeRef(YOUTUBE_USERNAME, path[1])
    if len(path) >= 2 and path[0] == "c":
        raise LinkError(
            "YouTube can't look up /c/ links. Paste the channel's @handle link or its "
            "youtube.com/channel/UC... link instead."
        )
    raise LinkError(
        "Paste a YouTube channel link, such as youtube.com/@name or youtube.com/channel/UC..."
    )


def parse_tiktok(url: str) -> str:
    """Return the @username a TikTok profile link points to."""
    path = _split(url, {"tiktok.com"}, "TikTok")
    if path and path[0].startswith("@") and _HANDLE.match(path[0][1:]):
        return path[0]
    raise LinkError("Paste a TikTok profile link, such as tiktok.com/@name")


# Instagram paths that are pages, not profiles.
_INSTAGRAM_PAGES = {
    "p",
    "reel",
    "reels",
    "stories",
    "explore",
    "accounts",
    "direct",
    "tv",
    "about",
    "developer",
    "legal",
    "web",
}


def parse_instagram(url: str) -> str:
    """Return the @username an Instagram profile link points to."""
    path = _split(url, {"instagram.com"}, "Instagram")
    if path and path[0].lower() not in _INSTAGRAM_PAGES and _HANDLE.match(path[0]):
        return "@" + path[0]
    raise LinkError("Paste an Instagram profile link, such as instagram.com/name")
