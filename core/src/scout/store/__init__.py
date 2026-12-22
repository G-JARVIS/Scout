"""The encrypted store: one SQLCipher file, opened in one place.

ADR 0002. `open_store` is the whole public surface for everything but tests: it
resolves the key from Credential Manager, opens the file, and brings the schema
up to date.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from scout.config import app_paths
from scout.store.connection import (
    Connection,
    DatabaseError,
    DatabaseKeyError,
    IntegrityError,
    StoreError,
    connect,
    open_database,
)
from scout.store.keys import DATABASE_KEY_REF, ensure_database_key
from scout.store.migrations import (
    Migration,
    MigrationError,
    apply_migrations,
    available_migrations,
    schema_version,
)

__all__ = [
    "DATABASE_KEY_REF",
    "Connection",
    "DatabaseError",
    "DatabaseKeyError",
    "IntegrityError",
    "Migration",
    "MigrationError",
    "StoreError",
    "apply_migrations",
    "available_migrations",
    "connect",
    "ensure_database_key",
    "open_database",
    "open_store",
    "schema_version",
]


@contextmanager
def open_store(path: Path | None = None) -> Iterator[Connection]:
    """Open the user's database, migrated and ready.

    Args:
        path: Overrides the location. Defaults to the path in the data model.
    """
    database = path or app_paths().database
    key = ensure_database_key()
    with connect(database, key) as connection:
        apply_migrations(connection, database)
        yield connection
