"""The Google sign-in client that ships with ViewFlare (type "Desktop app").

These two values are PUBLIC. An installed app cannot keep a secret: Google's own documentation
says the "client secret" of a Desktop app is not confidential, and every copy of ViewFlare
needs it to finish a sign-in. What protects users is PKCE, the loopback redirect and the
read-only scopes, not this value. It is only an identity for ViewFlare, never a key to anyone's
data.

They stay empty in the repository until the maintainer creates the client (see "Maintainer
setup" in the README). While empty, ViewFlare falls back to "bring your own client". To fill
them, put the maintainer's values below in a release commit. The secret scanners are told to
accept this one file (see `.gitleaks.toml` and `.gitguardian.yaml`).

A client set by the user in Settings or in `.env` always wins over this one.
"""

from __future__ import annotations

CLIENT_ID = ""
CLIENT_SECRET = ""


def credentials() -> tuple[str, str] | None:
    """The built-in client ID and secret, or None until the maintainer has filled them in."""
    client_id, client_secret = CLIENT_ID.strip(), CLIENT_SECRET.strip()
    return (client_id, client_secret) if client_id and client_secret else None


def loopback_redirect(host: str, port: int) -> str:
    """The redirect address Google accepts for a Desktop client: this computer, any port.

    Google lets a Desktop client use `http://127.0.0.1:<port>` or `http://[::1]:<port>` with
    an optional path, so the address is built from the port ViewFlare really listens on.
    """
    address = "[::1]" if host == "::1" else "127.0.0.1"
    return f"http://{address}:{port}/api/google/callback"
