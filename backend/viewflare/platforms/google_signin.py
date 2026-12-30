"""Signing in to ViewFlare with Google: the person's identity and nothing else.

Separate from `platforms/google.py`, which reads a YouTube channel with its own permissions.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
from dataclasses import dataclass

import httpx
from httpx_oauth.clients.google import GoogleOAuth2
from httpx_oauth.exceptions import HTTPXOAuthError

SCOPES = ["openid", "email", "profile"]
# The OpenID Connect answer about the person: it says whether the address is verified.
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"


class SignInError(RuntimeError):
    """Google could not be reached, or did not say who this is."""


@dataclass(frozen=True)
class Identity:
    subject: str
    email: str
    email_verified: bool
    name: str | None


class GoogleSignIn(GoogleOAuth2):
    def __init__(self, client_id: str, client_secret: str) -> None:
        super().__init__(client_id, client_secret, scopes=SCOPES)

    def authorization_url(self, redirect_uri: str, state: str, verifier: str) -> str:
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        return asyncio.run(
            self.get_authorization_url(
                redirect_uri,
                state,
                code_challenge=challenge.rstrip(b"=").decode(),
                code_challenge_method="S256",
                extras_params={"prompt": "select_account"},
            )
        )

    def identity(self, code: str, redirect_uri: str, verifier: str) -> Identity:
        """Exchange the code and ask Google who signed in."""
        return asyncio.run(self._identity(code, redirect_uri, verifier))

    async def _identity(self, code: str, redirect_uri: str, verifier: str) -> Identity:
        try:
            token = await self.get_access_token(code, redirect_uri, verifier)
            async with self.get_httpx_client() as client:
                response = await client.get(
                    USERINFO_URL,
                    headers={"Authorization": f"Bearer {token['access_token']}"},
                )
            response.raise_for_status()
            data = response.json()
            return Identity(
                subject=str(data["sub"]),
                email=str(data.get("email") or ""),
                # Only Google's own `true` counts.
                email_verified=data.get("email_verified") is True,
                name=str(data["name"]) if data.get("name") else None,
            )
        except (HTTPXOAuthError, httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            # The message may quote Google's reply: only the kind of error is passed on.
            raise SignInError(type(exc).__name__) from None
