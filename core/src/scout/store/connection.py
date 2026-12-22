"""Opening the encrypted database (T0.12).

ADR 0002 and `06-data-model.md` §1: one SQLCipher file at
``%LOCALAPPDATA%\\Scout\\data\\scout.db``, AES-256, key in Windows Credential
Manager. This module is the only place that opens it, so the pragmas that make
that true are applied in exactly one place.

Opening is not just `connect`. A SQLCipher file opened with the wrong key looks
like a corrupt file rather than a locked one, so the key is verified by reading
``sqlite_master`` before the connection is handed back — a caller should get
`DatabaseKeyError` for a wrong key, not `DatabaseError` for a file that is
perfectly fine.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Final

import sqlite_vec
from sqlcipher3 import dbapi2 as sqlcipher

from scout.log import get_logger

__all__ = [
    "Connection",
    "DatabaseError",
    "DatabaseKeyError",
    "IntegrityError",
    "StoreError",
    "connect",
    "open_database",
]

# sqlcipher3 is a fork of the stdlib driver with its *own* exception hierarchy:
# `sqlite3.IntegrityError` will not catch one of these. Re-exported here so a
# caller has one place to import from and cannot catch the wrong family.
Connection = sqlcipher.Connection
DatabaseError = sqlcipher.DatabaseError
IntegrityError = sqlcipher.IntegrityError

log = get_logger(__name__)

# 4 KiB pages are SQLCipher 4's default; stated rather than assumed, because
# changing it later makes every existing file unreadable.
CIPHER_PAGE_SIZE: Final = 4096
BUSY_TIMEOUT_MS: Final = 5000
EMBEDDING_DIMENSIONS: Final = 384


class StoreError(Exception):
    """The database could not be opened or used."""


class DatabaseKeyError(StoreError):
    """The key is wrong, or the file is not a SQLCipher database."""


def _apply_pragmas(connection: sqlcipher.Connection, key: str) -> None:
    # The key must be the first statement on the connection: anything before it
    # is executed against an unreadable file.
    connection.execute(f"PRAGMA key = \"x'{key}'\"")
    connection.execute(f"PRAGMA cipher_page_size = {CIPHER_PAGE_SIZE}")
    connection.execute("PRAGMA foreign_keys = ON")
    # WAL keeps a reader from blocking the writer, which matters because the
    # audit log is written on the request path.
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA synchronous = NORMAL")
    connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")


def _open_with_key(connection: sqlcipher.Connection, key: str, path: Path) -> None:
    """Apply the pragmas and prove the key opens the file.

    A SQLCipher file opened with the wrong key reports "file is not a database",
    which is true of the bytes the driver can see and misleading about the
    cause. Both the pragmas and the first read are translated here, so a caller
    always learns that it is the key.
    """
    try:
        _apply_pragmas(connection, key)
        connection.execute("SELECT count(*) FROM sqlite_master").fetchone()
    except sqlcipher.DatabaseError as exc:
        raise DatabaseKeyError(
            f"{path} could not be read: the key is wrong, or this is not a SQLCipher database"
        ) from exc


def _load_vector_extension(connection: sqlcipher.Connection) -> None:
    """Load sqlite-vec, which provides the ``vec0`` table in migration 0001."""
    try:
        connection.enable_load_extension(True)
        sqlite_vec.load(connection)
    except sqlcipher.Error as exc:
        raise StoreError("could not load the sqlite-vec extension") from exc
    finally:
        # Left off afterwards: nothing else in Scout loads an extension, and an
        # open loader is a way to execute code from a file path.
        connection.enable_load_extension(False)


def open_database(path: Path, key: str, *, create_parents: bool = True) -> sqlcipher.Connection:
    """Open the encrypted database and return a verified connection.

    Args:
        path: The database file. Created if it does not exist.
        key: The 64-character hex key from Credential Manager.
        create_parents: Create the containing directory if missing.

    Raises:
        DatabaseKeyError: The key does not open the file.
        StoreError: The extension could not be loaded.
    """
    if create_parents:
        path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlcipher.connect(str(path), isolation_level=None)
    connection.row_factory = sqlcipher.Row
    try:
        _open_with_key(connection, key, path)
        _load_vector_extension(connection)
    except Exception:
        connection.close()
        raise

    log.debug("store.opened", path=str(path))
    return connection


@contextmanager
def connect(path: Path, key: str) -> Iterator[sqlcipher.Connection]:
    """Open the database for the duration of a block, then close it."""
    connection = open_database(path, key)
    try:
        yield connection
    finally:
        connection.close()
