"""Encryption of the secrets stored in the database (Google tokens).

The key comes from VIEWFLARE_SECRET_KEY in `.env`, never from the database or Git, so a
copy of the database file alone does not give access to anyone's account.
"""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken

KEY_HELP = (
    'Create one with: python -c "from cryptography.fernet import Fernet; '
    'print(Fernet.generate_key().decode())"'
)


class VaultError(ValueError):
    """The key is not usable, or a stored secret can't be decrypted with it."""


class Vault:
    def __init__(self, key: str):
        try:
            self._fernet = Fernet(key.encode())
        except (ValueError, TypeError):
            raise VaultError(f"It must be a 44-character Fernet key. {KEY_HELP}") from None

    def encrypt(self, text: str) -> str:
        return self._fernet.encrypt(text.encode()).decode()

    def decrypt(self, token: str) -> str:
        try:
            return self._fernet.decrypt(token.encode()).decode()
        except InvalidToken:
            raise VaultError(
                "A stored Google token can't be read with VIEWFLARE_SECRET_KEY. "
                "Was the key changed? Connect Google again."
            ) from None
