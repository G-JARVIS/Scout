"""The database key (T0.12).

The key is 32 random bytes, created once, and it lives in Windows Credential
Manager under ``database/key`` — never in a file, never in the database it
opens, never in a log line. There is no recovery path by design: losing the
Credential Manager entry means losing the data, which is the trade for a local
database that a stolen laptop cannot read.
"""

from __future__ import annotations

import secrets
from typing import Final

from scout.config.secrets import (
    SecretNotFoundError,
    read_secret,
    secret_ref_for,
    write_secret,
)
from scout.log import get_logger

__all__ = ["DATABASE_KEY_REF", "KEY_BYTES", "ensure_database_key"]

log = get_logger(__name__)

KEY_BYTES: Final = 32  # AES-256
DATABASE_KEY_REF: Final = secret_ref_for("database", "key")


def ensure_database_key() -> str:
    """Return the database key, creating it on first run.

    Returns:
        The key as 64 lower-case hex characters, which is what
        ``PRAGMA key = "x'...'"`` expects: passing raw hex skips SQLCipher's key
        derivation, so the stored value *is* the key rather than a password.
    """
    try:
        return read_secret(DATABASE_KEY_REF)
    except SecretNotFoundError:
        key = secrets.token_hex(KEY_BYTES)
        write_secret(DATABASE_KEY_REF, key)
        log.info("store.key_created", ref=DATABASE_KEY_REF, bits=KEY_BYTES * 8)
        return key
