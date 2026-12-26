"""Secrets, through Windows Credential Manager only (T0.11).

`04-security-privacy.md`: provider keys and the database key live in Credential
Manager and nowhere else. The database stores ``providers.secret_ref``, the
*name* of an entry, never its value — so this module is the only path from a
name to a secret, and nothing here returns, logs or formats a value by
accident.

Two habits enforced rather than documented:

- A value is never logged. Every log line here names the reference and says
  what happened to it, never what it was.
- A reference is a readable name, built by `secret_ref_for`, so a Credential
  Manager full of Scout entries is legible to the person who owns it.
"""

from __future__ import annotations

import keyring
from keyring.errors import KeyringError

from scout.log import get_logger

__all__ = [
    "SERVICE_NAME",
    "SecretNotFoundError",
    "SecretStoreError",
    "delete_secret",
    "read_secret",
    "secret_exists",
    "secret_ref_for",
    "write_secret",
]

SERVICE_NAME = "Scout"

log = get_logger(__name__)


class SecretStoreError(Exception):
    """Credential Manager could not be reached."""


class SecretNotFoundError(SecretStoreError):
    """No entry exists under that reference."""


def secret_ref_for(kind: str, name: str) -> str:
    """Build a reference, for example ``provider/groq`` or ``database/key``.

    Args:
        kind: What the secret is for: ``provider``, ``database``, ``plugin``.
        name: Which one, lower case.
    """
    cleaned_kind = kind.strip().lower()
    cleaned_name = name.strip().lower()
    if not cleaned_kind or not cleaned_name:
        raise ValueError("a secret reference needs both a kind and a name")
    return f"{cleaned_kind}/{cleaned_name}"


def read_secret(ref: str, *, routine: bool = False) -> str:
    """Return the secret stored under ``ref``.

    Args:
        ref: The entry's name.
        routine: The caller reads this all the time and expects it may be
            missing, so that is not worth a line in the log.

    Raises:
        SecretNotFoundError: There is no entry under that reference.
        SecretStoreError: Credential Manager could not be reached at all.
    """
    try:
        value = keyring.get_password(SERVICE_NAME, ref)
    except KeyringError as exc:
        log.exception("secret.store_unreachable", ref=ref, error=type(exc).__name__)
        raise SecretStoreError(f"could not reach the credential store for {ref}") from exc

    if value is None:
        if not routine:
            log.warning("secret.missing", ref=ref)
        raise SecretNotFoundError(f"no credential stored under {ref}")

    log.debug("secret.read", ref=ref)
    return value


def secret_exists(ref: str) -> bool:
    """Whether anything is stored under ``ref``, without returning it.

    Start-up needs to know whether a provider has a key, and a caller that only
    wants the answer should not be holding the value to get it: this returns a
    boolean and lets the string go (T2.30).

    Raises:
        SecretStoreError: Credential Manager could not be reached. Not reported
            as "no key": a store that cannot be read is a different problem
            from a key that is not there, and only one of them is fixed by
            pasting a key.
    """
    try:
        read_secret(ref)
    except SecretNotFoundError:
        return False
    return True


def write_secret(ref: str, value: str, *, routine: bool = False) -> None:
    """Store ``value`` under ``ref``, replacing whatever was there.

    Args:
        ref: The entry's name.
        value: What to keep.
        routine: The caller writes this all the time, so it is not worth a line
            in the log.

    Raises:
        ValueError: The value is empty. An empty secret is a mistake, and
            storing it would turn a missing key into a failing one later.
        SecretStoreError: Credential Manager could not be reached.
    """
    if not value:
        raise ValueError(f"refusing to store an empty secret under {ref}")

    try:
        keyring.set_password(SERVICE_NAME, ref, value)
    except KeyringError as exc:
        log.exception("secret.store_unreachable", ref=ref, error=type(exc).__name__)
        raise SecretStoreError(f"could not write {ref} to the credential store") from exc

    if not routine:
        log.info("secret.written", ref=ref, length=len(value))


def delete_secret(ref: str) -> None:
    """Remove the entry under ``ref``. Missing is not an error.

    Deleting a provider should not fail because its key was already gone.
    """
    try:
        keyring.delete_password(SERVICE_NAME, ref)
    except keyring.errors.PasswordDeleteError:
        log.debug("secret.already_absent", ref=ref)
        return
    except KeyringError as exc:
        log.exception("secret.store_unreachable", ref=ref, error=type(exc).__name__)
        raise SecretStoreError(f"could not delete {ref} from the credential store") from exc

    log.info("secret.deleted", ref=ref)
