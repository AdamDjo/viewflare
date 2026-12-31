"""Signing in to ViewFlare and out, and the owner's invitations."""

from __future__ import annotations

from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from viewflare.accounts import attempts, invitations, sign_in, states, users
from viewflare.accounts.sessions import Sessions
from viewflare.accounts.users import CurrentUser
from viewflare.api.deps import Context, SignedIn, bad_request
from viewflare.core import limits
from viewflare.core.db import SYSTEM, open_db
from viewflare.platforms.google_signin import GoogleSignIn, SignInError

STATE_COOKIE = "viewflare_sign_in"


class Start(BaseModel):
    invitation: str | None = Field(default=None, max_length=200)


class Limits(BaseModel):
    """What every guest gets: YouTube channels, and YouTube units a day."""

    channels: int = Field(ge=0, le=1000)
    units: int = Field(ge=0, le=limits.REFRESH_BUDGET)


class PersonLimits(BaseModel):
    """One guest's own limits; null is the default."""

    channels: int | None = Field(None, ge=0, le=1000)
    units: int | None = Field(None, ge=0, le=limits.REFRESH_BUDGET)


def need_accounts(request: Request) -> None:
    if not request.app.state.settings.accounts:
        raise HTTPException(status_code=404, detail="Accounts mode is off.")


def owner_only(request: Request, user: SignedIn) -> CurrentUser:
    need_accounts(request)
    if not user.is_owner:
        raise bad_request(None, "Only the owner manages invitations.", status=403)
    return user


Owner = Annotated[CurrentUser, Depends(owner_only)]
ACCOUNTS = [Depends(need_accounts)]


def router(ctx: Context, sessions: Sessions) -> APIRouter:
    settings = ctx.settings
    api = APIRouter(prefix="/api")
    secure = settings.address.startswith("https://")
    state_cookie = ("__Host-" if secure else "") + STATE_COOKIE

    def client(request: Request) -> str:
        address = request.client.host if request.client else ""
        if settings.behind_proxy:
            # The proxy appends the address it saw; what comes before it, anyone can write.
            lines = request.headers.getlist("x-forwarded-for")
            forwarded = lines[-1].rsplit(",", 1)[-1].strip() if lines else ""
            address = forwarded or address
        return attempts.client_key(address)

    def google() -> GoogleSignIn:
        return GoogleSignIn(settings.sign_in_client_id, settings.sign_in_client_secret)

    @api.get("/auth/session")
    def session(request: Request) -> dict:
        """Which mode the app is in, and who is signed in. With public pages on, the app
        links to them."""
        if not settings.accounts:
            return {"accounts": False, "user": None}
        token = request.cookies.get(sessions.cookie, "")
        user = sessions.user(token)
        answer = {
            "accounts": True,
            "user": user and {"email": user.email, "name": user.name, "is_owner": user.is_owner},
        }
        if settings.public_pages:
            answer["public_pages"] = True
        return answer

    @api.post("/auth/google/start", dependencies=ACCOUNTS)
    def start(body: Start, request: Request) -> Response:
        """Begin signing in: the Google address to open."""
        with open_db(settings.database_url, SYSTEM) as conn:
            if not attempts.count(conn, client(request)):
                raise bad_request(None, "Too many attempts. Try again in 15 minutes.", status=429)
            state, browser, verifier = states.create(conn, body.invitation)
        url = google().authorization_url(settings.sign_in_redirect_uri, state, verifier)
        response = JSONResponse({"url": url})
        response.set_cookie(
            state_cookie,
            browser,
            max_age=int(states.MAX_AGE.total_seconds()),
            secure=secure,
            httponly=True,
            samesite="lax",
        )
        return response

    @api.get("/auth/google/callback", include_in_schema=False, dependencies=ACCOUNTS)
    def callback(
        request: Request, state: str = "", code: str = "", error: str = ""
    ) -> RedirectResponse:
        """Where Google sends the browser back. Always ends on a fixed place of the app."""

        def refused(reason: str) -> RedirectResponse:
            response = RedirectResponse(f"/#/sign-in?{urlencode({'error': reason})}", 303)
            response.delete_cookie(state_cookie, secure=secure, httponly=True, samesite="lax")
            return response

        browser = request.cookies.get(state_cookie)
        if not browser:
            # No sign-in started here: not an attempt. Another page can send a browser to
            # this address (an image is enough), and must not use up its attempts.
            return RedirectResponse("/#/sign-in?error=failed", 303)
        with open_db(settings.database_url, SYSTEM) as conn:
            if not attempts.count(conn, client(request)):
                return refused("too_many")
            taken = states.take(conn, state, browser)
        if taken is None:
            return refused("failed")
        if error or not code:
            return refused("refused")
        verifier, invitation_hash = taken
        try:
            identity = google().identity(code, settings.sign_in_redirect_uri, verifier)
            token = sign_in.sign_in(
                sessions,
                settings,
                subject=identity.subject,
                email=identity.email,
                email_verified=identity.email_verified,
                name=identity.name,
                invitation_hash=invitation_hash,
                previous_token=request.cookies.get(sessions.cookie),
            )
        except SignInError:
            return refused("failed")
        except sign_in.Refused as exc:
            return refused(exc.code)
        response = RedirectResponse("/#/", 303)
        for header, value in sessions.login_response(token).raw_headers:
            if header == b"set-cookie":
                response.raw_headers.append((header, value))
        response.delete_cookie(state_cookie, secure=secure, httponly=True, samesite="lax")
        return response

    @api.post("/auth/sign-out", dependencies=ACCOUNTS)
    def sign_out(request: Request) -> Response:
        sessions.end(request.cookies.get(sessions.cookie, ""))
        return sessions.logout_response()

    @api.get("/invitations")
    def list_invitations(user: Owner) -> dict:
        with open_db(settings.database_url, user.id) as conn:
            return {"invitations": invitations.pending(conn)}

    @api.post("/invitations")
    def create_invitation(user: Owner) -> dict:
        """A new invitation link. It is shown this once: only its hash is kept."""
        with open_db(settings.database_url, user.id) as conn:
            made = invitations.create(conn, user.id)
        link = f"{settings.address}/#/invite/{made['token']}"
        return {"id": made["id"], "expires_at": made["expires_at"], "link": link}

    @api.delete("/invitations/{invitation_id}")
    def revoke_invitation(invitation_id: int, user: Owner) -> dict:
        with open_db(settings.database_url, user.id) as conn:
            if not invitations.revoke(conn, invitation_id):
                raise bad_request(None, "This invitation is no longer open.", status=404)
        return {"revoked": True}

    @api.get("/people")
    def list_people(user: Owner) -> dict:
        with open_db(settings.database_url, user.id) as conn:
            return {"people": users.guests(conn), "defaults": limits.defaults(conn)}

    @api.put("/limits")
    def set_default_limits(body: Limits, user: Owner) -> dict:
        with open_db(settings.database_url, user.id) as conn:
            limits.set_defaults(conn, body.channels, body.units)
            return limits.defaults(conn)

    @api.put("/people/{person_id}/limits")
    def set_person_limits(person_id: int, body: PersonLimits, user: Owner) -> dict:
        with open_db(settings.database_url, user.id) as conn:
            if not limits.set_personal(conn, person_id, body.channels, body.units):
                raise bad_request(None, "This person no longer has access.", status=404)
        return {"saved": True}

    @api.delete("/people/{person_id}")
    def remove_person(person_id: int, user: Owner) -> dict:
        with open_db(settings.database_url, user.id) as conn:
            if not users.remove_guest(conn, person_id):
                raise bad_request(None, "This person has no access to remove.", status=404)
        return {"removed": True}

    return api
