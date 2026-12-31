"""The public pages: off unless asked for, and then readable by anyone, giving nothing away."""

import dataclasses
import html
import re
from pathlib import Path

import database
import pytest
from fake_google import FakeGoogle, person
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

from viewflare import __version__
from viewflare.accounts import attempts
from viewflare.api import public_pages
from viewflare.app import create_app
from viewflare.core.config import Settings, load_settings
from viewflare.core.db import SYSTEM, init_db, open_db

OWNER = person("sub-owner", "owner@example.com")
PATHS = ["/", "/privacy", "/terms", "/contact"]


@pytest.fixture
def web(tmp_path):
    """What `npm run build` leaves: the app, and the pages with their placeholders."""
    app = tmp_path / "web"
    pages = tmp_path / "web_pages"
    app.mkdir()
    pages.mkdir()
    (app / "index.html").write_text("<title>app</title>")
    for name in public_pages.PAGES.values():
        (pages / f"{name}.html").write_text(
            f"<title>{name}</title>{{{{operator_name}}}}|{{{{operator_country}}}}|"
            '<a href="mailto:{{contact_email}}">{{contact_email}}</a>|{{backup_days}}'
        )
    return {"web_dir": app, "pages_dir": pages}


@pytest.fixture
def settings(tmp_path):
    init_db(database.URL)
    return Settings(
        database_url=database.URL,
        data_dir=tmp_path,
        accounts=True,
        owner_email="owner@example.com",
        sign_in_client_id="client-id",
        sign_in_client_secret="client-secret",
        public_pages=True,
        operator_name="Example <Studio> {{backup_days}}",
        operator_country="Exampleland",
        contact_email="contact@example.com",
        backup_days=14,
    )


def browser(settings, web) -> TestClient:
    return TestClient(
        create_app(settings, **web), base_url="http://localhost", follow_redirects=False
    )


@pytest.mark.parametrize(
    ("changes", "said"),
    [
        ({"accounts": False}, "VIEWFLARE_ACCOUNTS"),
        ({"operator_name": ""}, "VIEWFLARE_OPERATOR_NAME"),
        ({"operator_country": ""}, "VIEWFLARE_OPERATOR_COUNTRY"),
        ({"contact_email": ""}, "VIEWFLARE_CONTACT_EMAIL"),
        ({"contact_email": "contact@example"}, "VIEWFLARE_CONTACT_EMAIL"),
        ({"contact_email": 'a"@example.com'}, "VIEWFLARE_CONTACT_EMAIL"),
        ({"backup_days": 0}, "VIEWFLARE_BACKUP_DAYS"),
    ],
)
def test_turned_on_half_set_up_the_app_does_not_start(settings, web, changes, said):
    with pytest.raises(SystemExit, match=said):
        create_app(dataclasses.replace(settings, **changes), **web)


def test_turned_on_without_built_pages_the_app_does_not_start(settings, web, tmp_path):
    with pytest.raises(SystemExit, match="npm run build"):
        create_app(settings, web_dir=web["web_dir"], pages_dir=tmp_path / "none")


def test_the_settings_from_the_environment():
    loaded = load_settings(
        {
            "VIEWFLARE_PUBLIC_PAGES": "on",
            "VIEWFLARE_OPERATOR_NAME": " Example Studio ",
            "VIEWFLARE_OPERATOR_COUNTRY": "Exampleland",
            "VIEWFLARE_CONTACT_EMAIL": "contact@example.com",
            "VIEWFLARE_BACKUP_DAYS": "14",
        }
    )
    assert (loaded.public_pages, loaded.operator_name, loaded.backup_days) == (
        True,
        "Example Studio",
        14,
    )
    assert load_settings({}).public_pages is False
    for wrong in ("0", "-1", "two", "1.5"):
        with pytest.raises(ValueError, match="VIEWFLARE_BACKUP_DAYS"):
            load_settings({"VIEWFLARE_BACKUP_DAYS": wrong})


@pytest.mark.parametrize("accounts", [True, False])
def test_off_nothing_changes(settings, web, accounts):
    off = dataclasses.replace(settings, public_pages=False, accounts=accounts)
    with browser(off, web) as client:
        assert client.get("/").text == "<title>app</title>"
        assert "content-security-policy" not in client.get("/").headers
        for path in [*PATHS[1:], "/app", "/robots.txt"]:
            assert client.get(path).status_code == 404, path
        assert "public_pages" not in client.get("/api/auth/session").json()


def test_anyone_reads_the_pages_with_the_operators_settings_in_them(settings, web):
    with browser(settings, web) as client:
        for path, name in public_pages.PAGES.items():
            answer = client.get(path)
            assert answer.status_code == 200, path
            assert f"<title>{name}</title>" in answer.text
            # Escaped, and a value that looks like a placeholder is not filled in.
            assert "Example &lt;Studio&gt; {{backup_days}}|Exampleland|" in answer.text
            assert answer.text.endswith("|14")
            assert "contact@example.com" not in answer.text
            assert "mailto:contact@example.com" in html.unescape(answer.text)
            assert client.head(path).status_code == 200


def test_the_pages_are_locked_down_and_give_nothing_of_the_server(settings, web):
    with browser(settings, web) as client:
        for path in PATHS:
            answer = client.get(path, headers={"cookie": "viewflare_session=made-up"})
            policy = answer.headers["content-security-policy"]
            assert "default-src 'none'" in policy and "frame-ancestors 'none'" in policy
            assert "unsafe" not in policy and "http" not in policy
            assert answer.headers["x-frame-options"] == "DENY"
            assert answer.headers["x-content-type-options"] == "nosniff"
            assert answer.headers["referrer-policy"] == "no-referrer"
            assert ("x-robots-tag" in answer.headers) == (path == "/contact")
            assert "set-cookie" not in answer.headers
            assert __version__ not in answer.text and "owner@example.com" not in answer.text
        robots = client.get("/robots.txt").text
        assert "Disallow: /api/" in robots and "Disallow: /app" in robots


def test_slash_is_the_app_for_whoever_is_signed_in(settings, web, monkeypatch):
    google = FakeGoogle(monkeypatch)
    with browser(settings, web) as client:
        visitor = client.get("/")
        assert "<title>home</title>" in visitor.text
        assert visitor.headers["vary"] == "Cookie"

        assert client.get("/index.html").headers["x-frame-options"] == "DENY"
        app = client.get("/app")
        assert app.text == "<title>app</title>"
        assert app.headers["x-robots-tag"] == "noindex"
        assert app.headers["x-frame-options"] == "DENY"

        start = client.post("/api/auth/google/start", json={}).json()["url"]
        state = re.search(r"state=([^&]+)", start)[1]
        back = client.get(
            "/api/auth/google/callback", params={"state": state, "code": google.code_for(OWNER)}
        )
        assert back.headers["location"] == "/#/"
        signed_in = client.get("/")
        assert signed_in.text == "<title>app</title>"
        assert signed_in.headers["vary"] == "Cookie"
        assert client.get("/api/auth/session").json()["public_pages"] is True

        client.post("/api/auth/sign-out")
        assert "<title>home</title>" in client.get("/").text


def test_the_only_routes_added_outside_the_api_are_the_pages(settings, web):
    app = create_app(settings, **web)
    outside = {
        (route.path, method)
        for route in iter_route_contexts(app.routes)
        if not str(getattr(route, "path", "")).startswith("/api")
        for method in getattr(route, "methods", None) or ()
    }
    assert outside == {
        (path, method)
        for path in [*PATHS, "/app", "/index.html", "/robots.txt"]
        for method in ("GET", "HEAD")
    }


def test_the_pages_of_the_build_use_no_other_placeholder(settings, web):
    sources = Path(__file__).parents[2] / "frontend" / "src" / "public"
    used = {
        found
        for source in sources.glob("*.tsx")
        for found in re.findall(r"'\{\{([a-z_]+)\}\}'", source.read_text("utf-8"))
    }
    assert used == {"operator_name", "operator_country", "contact_email", "backup_days"}


def test_sign_in_addresses_are_erased_once_they_stop_counting(settings):
    with open_db(database.APP_URL, SYSTEM) as conn:
        attempts.count(conn, "192.0.2.1")
        attempts.prune(conn)
        assert conn.execute("SELECT count(*) FROM sign_in_attempts").fetchone()[0] == 1
        conn.execute("UPDATE sign_in_attempts SET attempted_at = now() - interval '16 minutes'")
        attempts.prune(conn)
        assert conn.execute("SELECT count(*) FROM sign_in_attempts").fetchone()[0] == 0
