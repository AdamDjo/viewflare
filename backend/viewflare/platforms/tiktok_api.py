"""TikTok's Login Kit (desktop) and Display API, read-only.

The user creates their own app at developers.tiktok.com and puts its keys in `.env`. Only read
scopes are asked for. Every network call goes through `send`, which tests replace. Error messages
never include a URL, a token or a secret, nor TikTok's own text.
"""

from __future__ import annotations

import contextlib
import hashlib
import http.client
import json
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from viewflare.core import deadline

AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
HOST = "open.tiktokapis.com"
TOKEN_URL = f"https://{HOST}/v2/oauth/token/"
REVOKE_URL = f"https://{HOST}/v2/oauth/revoke/"
USER_URL = f"https://{HOST}/v2/user/info/"
VIDEOS_URL = f"https://{HOST}/v2/video/list/"

# Read-only, nothing else: the profile (ID and name), the username, and the public videos.
SCOPES = ("user.info.basic", "user.info.profile", "video.list")
USER_FIELDS = "open_id,union_id,display_name,username"
VIDEO_FIELDS = (
    "id,title,video_description,create_time,cover_image_url,duration,"
    "view_count,like_count,comment_count,share_count"
)
PAGE_SIZE = 20  # the most TikTok gives at once
MAX_PAGES = 500
TIMEOUT_SECONDS = 20
MAX_BODY_BYTES = 10 * 1024 * 1024

# The token is dead, or no longer covers what is read: the user has to sign in again.
RECONNECT_CODES = {"invalid_grant", "access_token_invalid", "scope_not_authorized"}
_CODE = re.compile(r"^[a-z0-9_]{1,40}$")


class TikTokError(RuntimeError):
    """TikTok could not be reached, or refused the request."""

    def __init__(self, message: str, status: int | None = None, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code

    @property
    def needs_reconnect(self) -> bool:
        return self.status == 401 or self.code in RECONNECT_CODES

    @property
    def rate_limited(self) -> bool:
        return self.status == 429 or self.code == "rate_limit_exceeded"


class _NoRedirect(HTTPRedirectHandler):
    """Never follow a redirect: urllib would resend the Authorization header to its target."""

    def redirect_request(self, *args, **kwargs):
        return None


_opener = build_opener(_NoRedirect)


def send(
    method: str,
    url: str,
    *,
    token: str | None = None,
    form: dict[str, str] | None = None,
    body: dict | None = None,
) -> bytes:
    """One HTTPS call; returns the raw reply. Replaced in tests."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != HOST:
        raise TikTokError("Refusing a call that does not go to TikTok.")
    headers = {"Accept": "application/json"}
    data = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if form is not None:
        data = urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    request = Request(url, data=data, headers=headers, method=method)
    deadline.check()
    try:
        with _opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            return response.read(MAX_BODY_BYTES)
    except HTTPError as exc:
        code = None
        with contextlib.suppress(Exception):
            code = _error_code(json.load(exc))
        raise _refused(exc.code, code) from None
    except (URLError, OSError, http.client.HTTPException) as exc:
        raise TikTokError(f"Can't reach TikTok ({type(exc).__name__}).") from None


def _error_code(data: dict) -> str | None:
    """The error code of a reply, or None when it says all is well.

    The sign-in endpoints answer {"error": "invalid_grant", ...}, the others
    {"error": {"code": "ok", ...}}.
    """
    error = data.get("error")
    code = error.get("code") if isinstance(error, dict) else error
    if code in (None, "", "ok"):
        return None
    return code if isinstance(code, str) and _CODE.match(code) else "unknown_error"


def _refused(status: int | None, code: str | None) -> TikTokError:
    detail = ", ".join(str(part) for part in (status, code) if part)
    return TikTokError(f"TikTok error ({detail}).", status, code)


def _json(*args, **kwargs) -> dict:
    raw = send(*args, **kwargs)
    try:
        data = json.loads(raw or b"{}")
    except ValueError:
        raise TikTokError("TikTok sent a reply that is not JSON.") from None
    if not isinstance(data, dict):
        raise _unreadable()
    code = _error_code(data)  # an error can come with a 200
    if code is not None:
        raise _refused(None, code)
    return data


def _unreadable() -> TikTokError:
    return TikTokError("TikTok sent a reply ViewFlare does not understand.")


# --- OAuth -------------------------------------------------------------------------------


def new_state() -> tuple[str, str]:
    """A random `state` (CSRF guard) and a PKCE code verifier."""
    return secrets.token_urlsafe(32), secrets.token_urlsafe(64)


def authorization_url(client_key: str, redirect_uri: str, state: str, verifier: str) -> str:
    params = {
        "client_key": client_key,
        "scope": ",".join(SCOPES),
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "state": state,
        # TikTok's desktop PKCE is not the usual one: the challenge is the SHA-256 in hex.
        "code_challenge": hashlib.sha256(verifier.encode()).hexdigest(),
        "code_challenge_method": "S256",
    }
    return f"{AUTH_URL}?{urlencode(params)}"


@dataclass(frozen=True)
class Tokens:
    access_token: str
    expires_in: int
    refresh_token: str
    refresh_expires_in: int
    scope: str
    open_id: str  # the user, as this TikTok app knows them


def _token_request(form: dict[str, str]) -> Tokens:
    data = _json("POST", TOKEN_URL, form=form)
    try:
        tokens = Tokens(
            access_token=str(data["access_token"]),
            expires_in=int(data["expires_in"]),
            refresh_token=str(data["refresh_token"]),
            refresh_expires_in=int(data["refresh_expires_in"]),
            scope=str(data.get("scope", "")),
            open_id=str(data["open_id"]),
        )
    except (KeyError, TypeError, ValueError):
        raise _unreadable() from None
    if not tokens.access_token or not tokens.refresh_token:
        raise _unreadable()
    return tokens


def exchange_code(
    client_key: str, client_secret: str, redirect_uri: str, code: str, verifier: str
) -> Tokens:
    return _token_request(
        {
            "client_key": client_key,
            "client_secret": client_secret,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
            "code": code,
            "code_verifier": verifier,
        }
    )


def refresh(client_key: str, client_secret: str, refresh_token: str) -> Tokens:
    """New tokens. TikTok may give a new refresh token: the one sent then stops working."""
    return _token_request(
        {
            "client_key": client_key,
            "client_secret": client_secret,
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        }
    )


def revoke_or_raise(client_key: str, client_secret: str, access_token: str) -> None:
    """Tell TikTok to forget the sign-in. Raises TikTokError when it did not."""
    raw = send(
        "POST",
        REVOKE_URL,
        form={"client_key": client_key, "client_secret": client_secret, "token": access_token},
    )
    try:
        data = json.loads(raw or b"{}")
    except ValueError:
        raise _unreadable() from None
    code = _error_code(data) if isinstance(data, dict) else None
    if code is not None:  # an error can come with a 200
        raise _refused(None, code)


def revoke(client_key: str, client_secret: str, access_token: str) -> None:
    """Tell TikTok to forget the sign-in. Best effort: a failure is not an error."""
    with contextlib.suppress(TikTokError):
        revoke_or_raise(client_key, client_secret, access_token)


def has_required_scopes(granted: str) -> bool:
    return set(SCOPES) <= set(granted.replace(" ", "").split(","))


# --- Display API -------------------------------------------------------------------------


@dataclass(frozen=True)
class Profile:
    user_id: str  # union_id: stays the same if the user moves to another of their TikTok apps
    username: str
    display_name: str


def user_info(token: str) -> Profile:
    """The signed-in account."""
    data = _json("GET", f"{USER_URL}?{urlencode({'fields': USER_FIELDS})}", token=token)
    try:
        user = data["data"]["user"]
        profile = Profile(
            user_id=str(user.get("union_id") or ""),
            username=str(user.get("username") or ""),
            display_name=str(user.get("display_name") or ""),
        )
    except (KeyError, TypeError, AttributeError):
        raise _unreadable() from None
    if not profile.user_id or not profile.username:
        raise TikTokError("TikTok did not say which account this is.")
    return profile


@dataclass(frozen=True)
class Video:
    video_id: str
    title: str
    published_at: str
    thumbnail_url: str | None  # TikTok's cover address stops working after a few hours
    duration_seconds: int | None
    views: int | None
    likes: int | None
    comments: int | None
    shares: int | None


def _count(value: object) -> int | None:
    """A figure as TikTok gives it; None (unknown, not zero) when it gives none."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def _video(item: dict) -> Video:
    lines = str(item.get("title") or item.get("video_description") or "").strip().splitlines()
    published = datetime.fromtimestamp(int(item["create_time"]), UTC)
    cover = item.get("cover_image_url")
    return Video(
        video_id=str(item["id"]),
        title=lines[0][:200] if lines else "Video",
        published_at=published.strftime("%Y-%m-%dT%H:%M:%SZ"),
        thumbnail_url=cover if isinstance(cover, str) and cover.startswith("https://") else None,
        duration_seconds=_count(item.get("duration")),
        views=_count(item.get("view_count")),
        likes=_count(item.get("like_count")),
        comments=_count(item.get("comment_count")),
        shares=_count(item.get("share_count")),
    )


def list_videos(token: str) -> list[Video]:
    """Every public video of the signed-in account, all pages."""
    url = f"{VIDEOS_URL}?{urlencode({'fields': VIDEO_FIELDS})}"
    found: dict[str, Video] = {}
    request: dict[str, int] = {"max_count": PAGE_SIZE}
    for _ in range(MAX_PAGES):
        data = _json("POST", url, token=token, body=request)
        try:
            page = data["data"]
            for item in page["videos"]:
                video = _video(item)
                found[video.video_id] = video
            if not page["has_more"]:
                return list(found.values())
            cursor = int(page["cursor"])
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError):
            raise _unreadable() from None
        if cursor == request.get("cursor"):
            raise _unreadable()
        request["cursor"] = cursor
    raise TikTokError("This account has more videos than ViewFlare can list.")
