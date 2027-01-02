"""The public pages: home, privacy, terms and contact, for anyone, without signing in.

Only registered with VIEWFLARE_PUBLIC_PAGES=on. The pages are written to HTML when the
interface is built; here they only get the operator's settings. They open no `/api` route and
say nothing of the server. `/` shows the home page to a visitor and the app to whoever is
signed in; `/app` is the app's address for everyone else (sign-in and invitation links land
there, see frontend/public/public-pages.js).
"""

from __future__ import annotations

import html
import re
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response

from viewflare.accounts.sessions import Sessions
from viewflare.core.config import Settings

# Address -> file of the build. The first one is the home page.
PAGES = {"/": "home", "/privacy": "privacy", "/terms": "terms", "/contact": "contact"}
# Kept out of search engines: the contact page holds the address.
UNLISTED = {"/contact"}
_PLACEHOLDER = re.compile(r"\{\{([a-z_]+)\}\}")
# Nothing but this server's own files; no script or style written in a page.
_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self' data:; "
    "img-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
_HEADERS = {
    "Content-Security-Policy": _POLICY,
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}
# The app is served as it always was, but never in a frame nor in a search engine.
_APP_HEADERS = {
    "Content-Security-Policy": "frame-ancestors 'none'",
    "X-Frame-Options": "DENY",
    "X-Robots-Tag": "noindex",
    "Cache-Control": "no-cache",
}
_ROBOTS = "User-agent: *\nDisallow: /api/\nDisallow: /app\n"
_METHODS = ["GET", "HEAD"]


def _address(email: str) -> str:
    """Written as character references: a browser and a screen reader read the address, a
    robot that only looks for one in the source does not find it."""
    return "".join(f"&#{ord(char)};" for char in email)


def load(settings: Settings, web_dir: Path, pages_dir: Path) -> dict[str, str]:
    """The pages with the operator's settings in them. Stops the start when not built."""
    values = {
        "operator_name": html.escape(settings.operator_name),
        "operator_country": html.escape(settings.operator_country),
        "contact_email": _address(settings.contact_email),
        "backup_days": str(settings.backup_days),
    }
    files = [pages_dir / f"{name}.html" for name in PAGES.values()]
    if not all(file.is_file() for file in [*files, web_dir / "index.html"]):
        raise SystemExit(
            "ViewFlare cannot start: VIEWFLARE_PUBLIC_PAGES is on but the pages are not built "
            "(run `npm run build` in frontend/)."
        )
    # One pass: a value that looks like a placeholder is left as it is.
    return {
        path: _PLACEHOLDER.sub(lambda found: values[found[1]], file.read_text("utf-8"))
        for path, file in zip(PAGES, files, strict=True)
    } | {"/app": (web_dir / "index.html").read_text("utf-8")}


def router(settings: Settings, sessions: Sessions, pages: dict[str, str]) -> APIRouter:
    routes = APIRouter()

    def app_page() -> Response:
        return HTMLResponse(pages["/app"], headers=_APP_HEADERS)

    def public(path: str) -> Response:
        headers = dict(_HEADERS)
        if path in UNLISTED:
            headers["X-Robots-Tag"] = "noindex"
        return HTMLResponse(pages[path], headers=headers)

    @routes.api_route("/", methods=_METHODS, include_in_schema=False)
    def home(request: Request) -> Response:
        """The app for whoever is signed in, as without public pages; else the home page."""
        token = request.cookies.get(sessions.cookie, "")
        response = app_page() if token and sessions.user(token) else public("/")
        response.headers["Vary"] = "Cookie"
        response.headers["Cache-Control"] = "no-cache"
        return response

    def app_address() -> Response:
        return app_page()

    # `/index.html` too: the static files would serve it without these headers.
    for path in ("/app", "/index.html"):
        routes.add_api_route(path, app_address, methods=_METHODS, include_in_schema=False)

    def add(path: str) -> None:
        def page() -> Response:
            return public(path)

        routes.add_api_route(path, page, methods=_METHODS, include_in_schema=False)

    for path in list(PAGES)[1:]:
        add(path)

    @routes.api_route("/robots.txt", methods=_METHODS, include_in_schema=False)
    def robots() -> Response:
        return PlainTextResponse(_ROBOTS)

    return routes
