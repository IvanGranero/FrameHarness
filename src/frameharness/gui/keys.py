"""The model API key in the system keyring. It is never written to settings or to a file of ours."""

from __future__ import annotations

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

SERVICE, ACCOUNT = "FrameHarness", "model-api-key"


def stored_key() -> str:
    """The stored key, or "" when there is none or the keyring cannot be read."""
    try:
        return keyring.get_password(SERVICE, ACCOUNT) or ""
    except (KeyringError, OSError):
        return ""


def store_key(key: str) -> None:
    """Raises ``KeyringError`` when there is no usable keyring: the key is then not saved anywhere."""
    keyring.set_password(SERVICE, ACCOUNT, key)


def forget_key() -> None:
    try:
        keyring.delete_password(SERVICE, ACCOUNT)
    except PasswordDeleteError:
        pass  # there was none
