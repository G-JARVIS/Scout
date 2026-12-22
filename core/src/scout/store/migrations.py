"""The migration runner (T0.12).

`06-data-model.md` §4: migrations are numbered SQL files, applied in order, and
the database is backed up before any of them runs. Three rules follow from a
local database nobody else holds a copy of:

- **Back up first.** The user's only copy is on their laptop. A failed
  migration that leaves no way back is data loss, not a bug report.
- **One transaction per migration.** Either the file applied or it did not.
- **Never go backwards.** A database written by a newer Scout is refused rather
  than downgraded, because the newer schema may hold columns this build would
  silently drop.
"""

from __future__ import annotations

import re
import shutil
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from scout.log import get_logger
from scout.store.connection import Connection, DatabaseError, StoreError

__all__ = [
    "Migration",
    "MigrationError",
    "apply_migrations",
    "available_migrations",
    "schema_version",
]

log = get_logger(__name__)

MIGRATIONS_DIR: Final = Path(__file__).parent / "migrations"
_FILENAME = re.compile(r"^(?P<version>\d{4})_(?P<name>[a-z0-9_]+)\.sql$")
BACKUPS_KEPT: Final = 5


class MigrationError(StoreError):
    """A migration could not be applied."""


@dataclass(frozen=True, slots=True)
class Migration:
    """One numbered SQL file."""

    version: int
    name: str
    path: Path

    @property
    def sql(self) -> str:
        return self.path.read_text(encoding="utf-8")


def available_migrations(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    """Every migration on disk, in order.

    Raises:
        MigrationError: A version number is missing or repeated. A gap means a
            migration was deleted rather than superseded, and applying what is
            left would produce a schema nobody has tested.
    """
    migrations: list[Migration] = []
    for path in sorted(directory.glob("*.sql")):
        match = _FILENAME.match(path.name)
        if match is None:
            raise MigrationError(f"{path.name} is not named NNNN_lower_case_name.sql")
        migrations.append(Migration(version=int(match["version"]), name=match["name"], path=path))

    expected = list(range(1, len(migrations) + 1))
    if [migration.version for migration in migrations] != expected:
        found = [migration.version for migration in migrations]
        raise MigrationError(f"migration versions are not 1..n without gaps: {found}")

    return migrations


def schema_version(connection: Connection) -> int:
    """The version recorded in the database; 0 for an empty one."""
    tables = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'profile'"
    ).fetchone()
    if tables is None:
        return 0

    row = connection.execute("SELECT schema_version FROM profile WHERE id = 1").fetchone()
    if row is None:
        return 0
    return int(row["schema_version"])


def _backup(path: Path) -> Path:
    """Copy the database beside itself, stamped, and prune old copies."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    backup = path.with_name(f"{path.stem}.{stamp}.bak")
    shutil.copy2(path, backup)

    existing = sorted(path.parent.glob(f"{path.stem}.*.bak"))
    for stale in existing[:-BACKUPS_KEPT]:
        stale.unlink(missing_ok=True)

    log.info("store.backed_up", backup=backup.name, kept=min(len(existing), BACKUPS_KEPT))
    return backup


def _apply_one(connection: Connection, migration: Migration) -> None:
    """Apply one file, all of it or none of it.

    ``executescript`` commits any open transaction before it starts, so the
    BEGIN has to live inside the script rather than around it. The script does
    not close the transaction, which leaves it open for the version update and
    the commit below — both of which take bound parameters.
    """
    try:
        connection.executescript(f"BEGIN;\n{migration.sql}")
        connection.execute(
            "UPDATE profile SET schema_version = ? WHERE id = 1", (migration.version,)
        )
        connection.execute("COMMIT")
    except Exception as exc:
        # The failure may have come before the BEGIN or after a COMMIT inside
        # the file, in which case there is nothing to roll back.
        with suppress(DatabaseError):
            connection.execute("ROLLBACK")
        raise MigrationError(
            f"migration {migration.version:04d}_{migration.name} failed and was rolled back"
        ) from exc


def apply_migrations(
    connection: Connection,
    database_path: Path | None = None,
    directory: Path = MIGRATIONS_DIR,
) -> int:
    """Bring the database up to the newest migration.

    Args:
        connection: An open, verified connection.
        database_path: The file behind it. Given, it is backed up before the
            first migration runs; omitted (an in-memory database in a test),
            nothing is copied.
        directory: Where the migration files are.

    Returns:
        The schema version after the run.

    Raises:
        MigrationError: A migration failed, or the database is newer than this
            build understands.
    """
    migrations = available_migrations(directory)
    current = schema_version(connection)
    newest = migrations[-1].version if migrations else 0

    if current > newest:
        raise MigrationError(
            f"the database is at schema {current} and this build knows {newest}. "
            "A newer Scout wrote it; upgrade rather than downgrade."
        )

    pending = [migration for migration in migrations if migration.version > current]
    if not pending:
        log.debug("store.schema_current", version=current)
        return current

    if database_path is not None and database_path.exists() and current > 0:
        _backup(database_path)

    for migration in pending:
        log.info("store.migrating", version=migration.version, name=migration.name)
        _apply_one(connection, migration)

    final = schema_version(connection)
    log.info("store.migrated", from_version=current, to_version=final)
    return final
