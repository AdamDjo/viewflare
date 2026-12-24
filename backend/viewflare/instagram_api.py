"""The Instagram API with Instagram Login, read-only.

The user generates a long-lived token for their own professional account in their Meta App
Dashboard and pastes it in ViewFlare. Every network call goes through `send`, which tests
replace. Error messages never include a URL or a token.
"""

from __future__ import annotations

import contextlib
import http.client
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

HOST = "graph.instagram.com"
API = f"https://{HOST}/v27.0"
REFRESH_URL = f"https://{HOST}/refresh_access_token"
TIMEOUT_SECONDS = 20
MAX_BODY_BYTES = 10 * 1024 * 1024
PAGE_SIZE = 50
MAX_PAGES = 100

MEDIA_FIELDS = (
    "id,caption,media_type,media_product_type,permalink,timestamp,"
    "thumbnail_url,media_url,like_count,comments_count"
)
# Meta documents these two for Facebook Login only: asked for, but not required.
OPTIONAL_FIELDS = ("caption", "media_product_type")

POST_METRICS = ("views", "reach", "likes", "comments", "shares", "saved")
REEL_METRICS = (*POST_METRICS, "ig_reels_avg_watch_time")

# Graph API error codes. 190 and 102: the token is dead. The others: too many calls.
TOKEN_CODES = {102, 190}
RATE_CODES = {4, 17, 32, 613, 80002}


class InstagramError(RuntimeError):
    """Instagram could not be reached, or refused the request."""

    def __init__(self, message: str, status: int | None = None, code: int | None = None):
        super().__init__(message)
        self.status = status
        self.code = code

    @property
    def needs_reconnect(self) -> bool:
        return self.status == 401 or self.code in TOKEN_CODES

    @property
    def rate_limited(self) -> bool:
        return self.status == 429 or self.code in RATE_CODES

    @property
    def not_permitted(self) -> bool:
        return self.code is not None and (self.code == 10 or 200 <= self.code < 300)

    @property
    def refused(self) -> bool:
        """Instagram has no such figure for this post: asking again would not help."""
        return self.status == 400 and not (
            self.needs_reconnect or self.rate_limited or self.not_permitted
        )


class _NoRedirect(HTTPRedirectHandler):
    """Never follow a redirect: the token is part of the address."""

    def redirect_request(self, *args, **kwargs):
        return None


_opener = build_opener(_NoRedirect)


def send(url: str) -> bytes:
    """One HTTPS GET; returns the raw reply. Replaced in tests."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != HOST:
        raise InstagramError("Refusing a call that does not go to Instagram.")
    request = Request(url, headers={"Accept": "application/json"}, method="GET")
    try:
        with _opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            return response.read(MAX_BODY_BYTES)
    except HTTPError as exc:
        code = None
        with contextlib.suppress(Exception):
            code = int(json.load(exc)["error"]["code"])
        # Meta's own text is left out: nothing it could echo ever reaches a page or a log.
        detail = f", code {code}" if code is not None else ""
        raise InstagramError(f"Instagram error {exc.code}{detail}.", exc.code, code) from None
    except (URLError, OSError, http.client.HTTPException) as exc:
        raise InstagramError(f"Can't reach Instagram ({type(exc).__name__}).") from None


def _get(url: str, **params: object) -> dict:
    try:
        data = json.loads(send(f"{url}?{urlencode(params)}"))
    except ValueError:
        raise InstagramError("Instagram sent a reply that is not JSON.") from None
    if not isinstance(data, dict):
        raise InstagramError("Instagram sent a reply ViewFlare does not understand.")
    return data


@dataclass(frozen=True)
class Profile:
    user_id: str  # the professional account ID ("id" is only this app's ID for it)
    username: str


def me(token: str) -> Profile:
    data = _get(f"{API}/me", fields="user_id,username", access_token=token)
    # Meta documents this reply wrapped in a "data" list; a flat one is read too.
    wrapped = data.get("data")
    if isinstance(wrapped, list) and wrapped and isinstance(wrapped[0], dict):
        data = wrapped[0]
    user_id, username = data.get("user_id"), data.get("username")
    if not user_id or not username:
        raise InstagramError("Instagram did not say which account this token is for.")
    return Profile(str(user_id), str(username))


@dataclass(frozen=True)
class Media:
    media_id: str
    media_type: str  # "reel", "video", "carousel" or "post"
    title: str
    published_at: str
    thumbnail_url: str | None
    likes: int | None
    comments: int | None


def _count(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _media(item: dict) -> Media | None:
    """One post as stored; None for a story, which lives a day and is not kept."""
    product = item.get("media_product_type")
    if product == "STORY":
        return None
    kind = item.get("media_type")
    if product == "REELS" or (kind == "VIDEO" and "/reel/" in str(item.get("permalink", ""))):
        media_type = "reel"
    else:
        media_type = {"VIDEO": "video", "CAROUSEL_ALBUM": "carousel"}.get(kind, "post")
    lines = str(item.get("caption") or "").strip().splitlines()
    return Media(
        media_id=str(item["id"]),
        media_type=media_type,
        title=lines[0][:200] if lines else ("Reel" if media_type == "reel" else "Post"),
        published_at=_utc(str(item["timestamp"])),
        thumbnail_url=item.get("thumbnail_url") if kind == "VIDEO" else item.get("media_url"),
        likes=_count(item.get("like_count")),
        comments=_count(item.get("comments_count")),
    )


def _utc(timestamp: str) -> str:
    """Instagram's "2026-12-05T10:00:00+0000" as ViewFlare stores dates."""
    moment = datetime.fromisoformat(timestamp)
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def list_media(token: str, user_id: str) -> list[Media]:
    """Every post and reel of the account, all pages."""
    found: list[Media] = []
    fields = MEDIA_FIELDS
    params: dict[str, object] = {"limit": PAGE_SIZE, "access_token": token}
    for _ in range(MAX_PAGES):
        try:
            data = _get(f"{API}/{user_id}/media", fields=fields, **params)
        except InstagramError as exc:
            if exc.code != 100 or fields != MEDIA_FIELDS:
                raise
            fields = ",".join(f for f in MEDIA_FIELDS.split(",") if f not in OPTIONAL_FIELDS)
            data = _get(f"{API}/{user_id}/media", fields=fields, **params)
        try:
            found += [m for item in data["data"] if (m := _media(item)) is not None]
            paging = data.get("paging") or {}
            if not paging.get("next"):
                return found
            # The next address is rebuilt from the cursor: the token is only sent where we say.
            params["after"] = paging["cursors"]["after"]
        except (KeyError, TypeError, ValueError, AttributeError):
            raise InstagramError("Instagram sent a reply ViewFlare does not understand.") from None
    raise InstagramError("This account has more posts than ViewFlare can list.")


def insights(token: str, media_id: str, reel: bool) -> dict[str, float]:
    """The figures Instagram has for one post. A metric it does not return is left out."""
    metrics = REEL_METRICS if reel else POST_METRICS
    data = _get(f"{API}/{media_id}/insights", metric=",".join(metrics), access_token=token)
    found: dict[str, float] = {}
    for entry in data.get("data") or []:
        try:
            value = entry["values"][0]["value"]
            if isinstance(value, int | float) and not isinstance(value, bool):
                found[str(entry["name"])] = value
        except (KeyError, IndexError, TypeError):
            continue  # no value: unknown, not zero
    return found


def refresh(token: str) -> tuple[str, int]:
    """A long-lived token renewed for another 60 days: (token, seconds it lasts)."""
    data = _get(REFRESH_URL, grant_type="ig_refresh_token", access_token=token)
    try:
        return str(data["access_token"]), int(data["expires_in"])
    except (KeyError, TypeError, ValueError):
        raise InstagramError("Instagram did not renew the token.") from None
