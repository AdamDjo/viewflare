"""Encryption of the secrets stored in the database (Google tokens).

The key comes from VIEWFLARE_SECRET_KEY in `.env`, or else from a file next to the database
(created on first start). It is never in the database or Git, so a copy of the database file
alone does not give access to anyone's account.
"""

from __future__ import annotations

import contextlib
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

KEY_HELP = (
    'Create one with: python -c "from cryptography.fernet import Fernet; '
    'print(Fernet.generate_key().decode())"'
)


KEY_FILE_NAME = "secret.key"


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
                "A stored secret can't be read with the current secret key. "
                "Was the key changed? Set it up again in Settings."
            ) from None


def read_key(directory: Path) -> str | None:
    """The key kept in `secret.key` in `directory`; None before anything created it."""
    path = directory / KEY_FILE_NAME
    if not path.exists():
        return None
    key = path.read_text(encoding="ascii", errors="replace").strip()
    try:
        Vault(key)
    except VaultError:
        raise VaultError(f"{path} does not hold a valid key. Fix or delete it.") from None
    return key


def load_or_create_key(directory: Path) -> str:
    """The key kept in `secret.key` in `directory`, created the first time.

    The file is private to the user where the OS allows it. An unreadable or invalid file is
    an error: a new key would silently make every stored secret unreadable.
    """
    path = directory / KEY_FILE_NAME
    if existing := read_key(directory):
        return existing
    directory.mkdir(parents=True, exist_ok=True)
    key = Fernet.generate_key().decode()
    # Written in full to a private temporary file, then linked into place: nobody ever sees a
    # half-written key, and a key another process just wrote is never overwritten.
    temp = directory / f".{KEY_FILE_NAME}.{os.getpid()}.tmp"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="ascii") as file:
            file.write(key)
            file.flush()
            os.fsync(file.fileno())
        try:
            os.link(temp, path)
        except FileExistsError:
            return load_or_create_key(directory)
    finally:
        with contextlib.suppress(OSError):
            temp.unlink()
    with contextlib.suppress(OSError):
        os.chmod(path, 0o600)
    return key
