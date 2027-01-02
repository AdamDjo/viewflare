"""Google OAuth and the YouTube Analytics and Reporting APIs, read-only.

Two read-only scopes are always requested; a third, read-only too, only when the user turns
real revenue on for a channel. Every network call goes through `send`,
which tests replace. Error messages never include a URL, a token or a secret.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import http.client
import json
import secrets
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from viewflare.core import deadline, reporting
from viewflare.platforms.errors import public_reason

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"
ANALYTICS_URL = "https://youtubeanalytics.googleapis.com/v2/reports"
REPORTING_URL = "https://youtubereporting.googleapis.com/v1"
REPORTING_HOST = "youtubereporting.googleapis.com"
REACH_REPORT = "channel_reach_basic_a1"
# The same two metrics, split by traffic source (and device, which ViewFlare sums away).
REACH_SOURCE_REPORT = "channel_reach_combined_a1"

# Read-only, nothing else. Checked again on the scopes Google says it granted.
SCOPES = (
    "https://www.googleapis.com/auth/yt-analytics.readonly",
    "https://www.googleapis.com/auth/youtube.readonly",
)
# Optional, per channel: estimated revenue. Never required for anything else.
REVENUE_SCOPE = "https://www.googleapis.com/auth/yt-analytics-monetary.readonly"
TIMEOUT_SECONDS = 20
MAX_BODY_BYTES = 50 * 1024 * 1024


class GoogleError(RuntimeError):
    """Google could not be reached, or refused the request."""

    def __init__(self, message: str, status: int | None = None, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code  # Google's OAuth error code, such as "invalid_grant"

    @property
    def needs_reconnect(self) -> bool:
        return self.code == "invalid_grant" or self.status == 401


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
    if urlparse(url).scheme != "https":
        raise GoogleError("Refusing a call that is not HTTPS.")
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
        code = reason = None
        try:
            error = json.load(exc).get("error")
            if isinstance(error, dict):
                reason = error.get("message")
            else:  # OAuth endpoints answer {"error": "invalid_grant", ...}
                code = error
        except Exception:
            reason = exc.reason
        shown = public_reason(reason or code)
        raise GoogleError(f"Google error {exc.code}: {shown}", exc.code, code) from None
    except (URLError, OSError, http.client.HTTPException) as exc:
        raise GoogleError(f"Can't reach Google ({type(exc).__name__}).") from None


def _json(*args, **kwargs) -> dict:
    raw = send(*args, **kwargs)
    try:
        data = json.loads(raw or b"{}")
    except ValueError:
        raise GoogleError("Google sent a reply that is not JSON.") from None
    if not isinstance(data, dict):
        raise GoogleError("Google sent a reply ViewFlare does not understand.")
    return data


# --- OAuth -------------------------------------------------------------------------------


def new_state() -> tuple[str, str]:
    """A random `state` (CSRF guard) and a PKCE code verifier."""
    return secrets.token_urlsafe(32), secrets.token_urlsafe(64)


def authorization_url(
    client_id: str, redirect_uri: str, state: str, verifier: str, *, revenue: bool = False
) -> str:
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join((*SCOPES, REVENUE_SCOPE) if revenue else SCOPES),
        "access_type": "offline",  # a refresh token, so no new sign-in every hour
        "prompt": "consent",  # Google only sends a refresh token on a consent screen
        "state": state,
        "code_challenge": challenge.rstrip(b"=").decode(),
        "code_challenge_method": "S256",
    }
    return f"{AUTH_URL}?{urlencode(params)}"


@dataclass(frozen=True)
class Tokens:
    access_token: str
    expires_in: int
    scope: str
    refresh_token: str | None


def _tokens(data: dict) -> Tokens:
    try:
        return Tokens(
            access_token=data["access_token"],
            expires_in=int(data.get("expires_in", 3600)),
            scope=str(data.get("scope", "")),
            refresh_token=data.get("refresh_token"),
        )
    except (KeyError, TypeError, ValueError):
        raise GoogleError("Google sent a sign-in reply ViewFlare does not understand.") from None


def exchange_code(
    client_id: str, client_secret: str, redirect_uri: str, code: str, verifier: str
) -> Tokens:
    return _tokens(
        _json(
            "POST",
            TOKEN_URL,
            form={
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": verifier,
            },
        )
    )


def refresh(client_id: str, client_secret: str, refresh_token: str) -> Tokens:
    return _tokens(
        _json(
            "POST",
            TOKEN_URL,
            form={
                "client_id": client_id,
                "client_secret": client_secret,
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            },
        )
    )


def revoke_or_raise(token: str) -> None:
    """Tell Google to forget a token. Raises GoogleError when it did not."""
    send("POST", REVOKE_URL, form={"token": token})


def revoke(token: str) -> None:
    """Tell Google to forget a token. Best effort: a failure is not an error."""
    with contextlib.suppress(GoogleError):
        revoke_or_raise(token)


def has_required_scopes(granted: str) -> bool:
    return set(SCOPES) <= set(granted.split())


def has_revenue_scope(granted: str) -> bool:
    return REVENUE_SCOPE in granted.split()


def own_channel_id(token: str) -> str | None:
    """The YouTube channel the signed-in Google account (or brand account) chose."""
    data = _json("GET", f"{CHANNELS_URL}?{urlencode({'part': 'id', 'mine': 'true'})}", token=token)
    items = data.get("items") or []
    return items[0].get("id") if items else None


def own_channel(token: str) -> dict | None:
    """The channel the signed-in Google account (or brand account) chose, with its details."""
    params = {"part": "snippet,brandingSettings", "mine": "true"}
    data = _json("GET", f"{CHANNELS_URL}?{urlencode(params)}", token=token)
    items = data.get("items") or []
    return items[0] if items and items[0].get("id") else None


# --- YouTube Data API: the owner's own uploads, for scheduled videos (1 unit per call) --

PLAYLIST_ITEMS_URL = "https://www.googleapis.com/youtube/v3/playlistItems"
VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"


def uploads_playlist(token: str) -> str | None:
    """The playlist that holds every upload of the signed-in channel."""
    params = {"part": "contentDetails", "mine": "true"}
    data = _json("GET", f"{CHANNELS_URL}?{urlencode(params)}", token=token)
    items = data.get("items") or []
    if not items:
        return None
    return items[0].get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")


def uploads_page(token: str, playlist_id: str, page_token: str | None = None) -> dict:
    """Up to 50 uploads with their privacy, private ones included for the owner."""
    params = {"part": "contentDetails,status", "playlistId": playlist_id, "maxResults": 50}
    if page_token:
        params["pageToken"] = page_token
    return _json("GET", f"{PLAYLIST_ITEMS_URL}?{urlencode(params)}", token=token)


def own_videos(token: str, video_ids: list[str]) -> list[dict]:
    """Up to 50 videos with their title, privacy and scheduled time (`status.publishAt`)."""
    params = {"part": "snippet,status,contentDetails", "id": ",".join(video_ids)}
    return _json("GET", f"{VIDEOS_URL}?{urlencode(params)}", token=token).get("items") or []


# --- YouTube Analytics API: average view duration and percentage, subscribers gained -----

ANALYTICS_BATCH = 200  # the API's page limit for the video dimension


def fetch_analytics(
    token: str, video_ids: list[str], start_date: str, end_date: str
) -> dict[str, tuple[float | None, int | None, float | None]]:
    """Lifetime average view duration (seconds), subscribers gained and average percentage
    viewed, by video ID."""
    found: dict[str, tuple[float | None, int | None, float | None]] = {}
    for start in range(0, len(video_ids), ANALYTICS_BATCH):
        params = {
            "ids": "channel==MINE",
            "startDate": start_date,
            "endDate": end_date,
            "metrics": "averageViewDuration,subscribersGained,averageViewPercentage",
            "dimensions": "video",
            "filters": "video==" + ",".join(video_ids[start : start + ANALYTICS_BATCH]),
            "sort": "-subscribersGained",
            "maxResults": ANALYTICS_BATCH,
        }
        data = _json("GET", f"{ANALYTICS_URL}?{urlencode(params)}", token=token)
        for row in data.get("rows") or []:
            try:
                video, duration, gained, percentage = row
                found[str(video)] = (
                    None if duration is None else float(duration),
                    None if gained is None else int(gained),
                    None if percentage is None else float(percentage),
                )
            except (TypeError, ValueError):
                continue  # one odd row must not hide the others
    return found


# --- YouTube Reporting API: thumbnail impressions and click-through rate ------------------
# The Analytics API has no click-through rate; Studio's figure comes from the daily
# "reach" report, which exists only from the day a reporting job is created.


def _report_json(*args, **kwargs) -> dict:
    reporting.reserve()
    try:
        return _json(*args, **kwargs)
    except GoogleError as exc:
        if exc.status == 429:
            reporting.back_off()
        raise


def ensure_reach_job(token: str, report_type: str = REACH_REPORT) -> str:
    """The ID of this channel's reporting job for a reach report, created on first use."""
    jobs = _report_json("GET", f"{REPORTING_URL}/jobs", token=token).get("jobs") or []
    for job in jobs:
        if job.get("reportTypeId") == report_type and job.get("id"):
            return job["id"]
    created = _report_json(
        "POST",
        f"{REPORTING_URL}/jobs",
        token=token,
        body={"reportTypeId": report_type, "name": f"ViewFlare {report_type}"},
    )
    if not created.get("id"):
        raise GoogleError("Google did not create the reporting job.")
    return created["id"]


def list_reach_reports(token: str, job_id: str, created_after: str | None) -> list[dict] | None:
    """Reports created after a time, oldest first, or None if the job is gone."""
    reports: list[dict] = []
    page_token = None
    while True:
        params = {"pageSize": 100}
        if created_after:
            params["createdAfter"] = created_after
        if page_token:
            params["pageToken"] = page_token
        try:
            data = _report_json(
                "GET", f"{REPORTING_URL}/jobs/{job_id}/reports?{urlencode(params)}", token=token
            )
        except GoogleError as exc:
            if exc.status == 404:
                return None
            raise
        reports += [r for r in data.get("reports") or [] if r.get("downloadUrl")]
        page_token = data.get("nextPageToken")
        if not page_token:
            break
    return sorted(reports, key=lambda report: report.get("createTime", ""))


def download_report(token: str, url: str) -> str:
    """The CSV of one report. The token is only ever sent to Google's reporting host."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != REPORTING_HOST:
        raise GoogleError("Google gave a report address ViewFlare does not trust.")
    reporting.reserve()
    try:
        return send("GET", url, token=token).decode("utf-8", errors="replace")
    except GoogleError as exc:
        if exc.status == 429:
            reporting.back_off()
        raise
