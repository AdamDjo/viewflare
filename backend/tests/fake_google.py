"""Google's side of a sign-in: its token and userinfo answers, without any network."""

from __future__ import annotations

from urllib.parse import parse_qs

import httpx

from viewflare.platforms.google_signin import USERINFO_URL, GoogleSignIn


def person(subject: str, email: str, **claims) -> dict:
    return {"sub": subject, "email": email, "email_verified": True, "name": "Sam", **claims}


class FakeGoogle:
    def __init__(self, monkeypatch) -> None:
        self.people: dict[str, dict] = {}
        self.exchanged: list[dict] = []
        transport = httpx.MockTransport(self._answer)
        monkeypatch.setattr(
            GoogleSignIn, "get_httpx_client", lambda _: httpx.AsyncClient(transport=transport)
        )

    def code_for(self, claims: dict) -> str:
        code = f"code-{len(self.people)}"
        self.people[code] = claims
        return code

    def _answer(self, request: httpx.Request) -> httpx.Response:
        if str(request.url) == USERINFO_URL:
            code = request.headers["authorization"].removeprefix("Bearer token-for-")
            return httpx.Response(200, json=self.people[code])
        assert request.url.host == "oauth2.googleapis.com"
        form = {name: values[0] for name, values in parse_qs(request.content.decode()).items()}
        self.exchanged.append(form)
        if form["code"] not in self.people:
            return httpx.Response(400, json={"error": "invalid_grant"})
        return httpx.Response(200, json={"access_token": f"token-for-{form['code']}"})
