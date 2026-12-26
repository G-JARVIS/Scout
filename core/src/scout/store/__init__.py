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
from scout.store.acl import restrict_to_user
from scout.store.connection import (
    Connection,
    DatabaseError,
    DatabaseKeyError,
    IntegrityError,
    StoreError,
    connect,
    open_database,
)
from scout.store.erase import erase_files, erase_keys, erase_talk_since
from scout.store.keys import DATABASE_KEY_REF, ensure_database_key
from scout.store.migrations import (
    Migration,
    MigrationError,
    apply_migrations,
    available_migrations,
    schema_version,
)
from scout.store.models import (
    Action,
    Command,
    Feedback,
    Memory,
    MemoryVector,
    Message,
    MetricsDay,
    Mode,
    Plugin,
    Profile,
    Provider,
    Record,
    Session,
    Setting,
    Suggestion,
    Task,
)
from scout.store.repositories import AppendOnlyError, Repository, Store
from scout.store.retention import CleanUp, RetentionJob, Windows, clean_up, empty_cache
from scout.store.transfer import ERASE_CONFIRMATION, Export, delete_all, export_all

__all__ = [
    "DATABASE_KEY_REF",
    "ERASE_CONFIRMATION",
    "Action",
    "AppendOnlyError",
    "CleanUp",
    "Command",
    "Connection",
    "DatabaseError",
    "DatabaseKeyError",
    "Export",
    "Feedback",
    "IntegrityError",
    "Memory",
    "MemoryVector",
    "Message",
    "MetricsDay",
    "Migration",
    "MigrationError",
    "Mode",
    "Plugin",
    "Profile",
    "Provider",
    "Record",
    "Repository",
    "RetentionJob",
    "Session",
    "Setting",
    "Store",
    "StoreError",
    "Suggestion",
    "Task",
    "Windows",
    "apply_migrations",
    "available_migrations",
    "clean_up",
    "connect",
    "delete_all",
    "empty_cache",
    "ensure_database_key",
    "erase_files",
    "erase_keys",
    "erase_talk_since",
    "export_all",
    "open_database",
    "open_store",
    "restrict_to_user",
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
    database.parent.mkdir(parents=True, exist_ok=True)
    # Before the file is opened, not after: the backups a migration writes land
    # in this folder, and a folder locked down a moment too late was readable
    # for that moment.
    restrict_to_user(database.parent)
    with connect(database, key) as connection:
        apply_migrations(connection, database)
        yield connection
