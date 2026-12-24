"""Tests for the encrypted store (T0.12).

The first test is the one that matters: a file written by Scout must not be
readable without the key. Everything else is the migration runner keeping its
promise that a user's only copy is never left half-migrated.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
import structlog

from scout.config.secrets import SERVICE_NAME
from scout.store import (
    DATABASE_KEY_REF,
    Connection,
    DatabaseKeyError,
    IntegrityError,
    MigrationError,
    apply_migrations,
    available_migrations,
    connect,
    ensure_database_key,
    open_database,
    open_store,
    schema_version,
)
from scout.store.migrations import MIGRATIONS_DIR
from tests.conftest import InMemoryKeyring

KEY = "a" * 64
OTHER_KEY = "b" * 64


@pytest.fixture
def database(tmp_path: Path) -> Path:
    return tmp_path / "data" / "scout.db"


def migrated(path: Path, key: str = KEY) -> Connection:
    connection = open_database(path, key)
    apply_migrations(connection, path)
    return connection


# Encryption


def test_the_file_on_disk_is_encrypted(database: Path) -> None:
    connection = migrated(database)
    connection.execute(
        "INSERT INTO sessions (id, channel, started_at) "
        "VALUES ('s1', 'voice', '2026-01-01T00:00:00Z')"
    )
    connection.execute("UPDATE profile SET display_name = 'spoken-in-confidence' WHERE id = 1")
    connection.close()

    raw = database.read_bytes()
    assert not raw.startswith(b"SQLite format 3")
    assert b"spoken-in-confidence" not in raw


def test_the_stdlib_driver_cannot_read_it(database: Path) -> None:
    migrated(database).close()

    with pytest.raises(sqlite3.DatabaseError):
        sqlite3.connect(str(database)).execute("SELECT 1 FROM profile").fetchall()


def test_the_wrong_key_is_reported_as_a_key_problem(database: Path) -> None:
    """Not as corruption: the file is fine, the key is not."""
    migrated(database).close()

    with pytest.raises(DatabaseKeyError):
        open_database(database, OTHER_KEY)


def test_the_right_key_reopens_it(database: Path) -> None:
    connection = migrated(database)
    connection.execute("UPDATE profile SET display_name = 'Gandharva' WHERE id = 1")
    connection.close()

    with connect(database, KEY) as reopened:
        row = reopened.execute("SELECT display_name FROM profile WHERE id = 1").fetchone()

    assert row["display_name"] == "Gandharva"


# Schema


def test_a_fresh_database_reaches_the_newest_version(database: Path) -> None:
    connection = open_database(database, KEY)
    version = apply_migrations(connection, database)

    assert version == available_migrations()[-1].version
    assert schema_version(connection) == version
    connection.close()


def test_every_table_in_the_data_model_exists(database: Path) -> None:
    connection = migrated(database)
    names = {
        row["name"]
        for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    connection.close()

    assert {
        "profile",
        "settings",
        "providers",
        "modes",
        "sessions",
        "messages",
        "commands",
        "actions",
        "plugins",
        "memories",
        "tasks",
        "suggestions",
        "feedback",
        "metrics_daily",
    } <= names


def test_the_vector_table_takes_384_dimensions(database: Path) -> None:
    connection = migrated(database)
    connection.execute(
        "INSERT INTO memory_vectors (memory_id, embedding) VALUES ('m1', ?)",
        (b"\x00\x00\x00\x00" * 384,),
    )
    count = connection.execute("SELECT count(*) AS n FROM memory_vectors").fetchone()["n"]
    connection.close()

    assert count == 1


def test_profile_cannot_have_a_second_row(database: Path) -> None:
    connection = migrated(database)

    with pytest.raises(IntegrityError):
        connection.execute(
            "INSERT INTO profile (id, display_name, schema_version, created_at) "
            "VALUES (2, 'x', 1, '2026-01-01T00:00:00Z')"
        )
    connection.close()


def test_foreign_keys_are_enforced(database: Path) -> None:
    connection = migrated(database)

    with pytest.raises(IntegrityError):
        connection.execute(
            "INSERT INTO messages (id, session_id, role, content, created_at) "
            "VALUES ('m1', 'no-such-session', 'user', 'hello', '2026-01-01T00:00:00Z')"
        )
    connection.close()


# The runner


def test_running_twice_changes_nothing(database: Path) -> None:
    connection = migrated(database)
    before = schema_version(connection)

    assert apply_migrations(connection, database) == before
    connection.close()


def test_the_database_is_backed_up_before_a_migration(database: Path, tmp_path: Path) -> None:
    migrated(database).close()
    backups_before = list(database.parent.glob("*.bak"))

    # A second migration, applied to a database that already has a schema.
    extra = tmp_path / "extra"
    extra.mkdir()
    for migration in available_migrations():
        (extra / migration.path.name).write_text(migration.sql, encoding="utf-8")
    added = len(available_migrations()) + 1
    (extra / f"{added:04d}_add_a_column.sql").write_text(
        "ALTER TABLE profile ADD COLUMN nickname TEXT;\n", encoding="utf-8"
    )

    connection = open_database(database, KEY)
    assert apply_migrations(connection, database, extra) == added
    connection.close()

    backups_after = list(database.parent.glob("*.bak"))
    assert len(backups_after) == len(backups_before) + 1


def test_a_failing_migration_is_rolled_back(database: Path, tmp_path: Path) -> None:
    migrated(database).close()

    broken = tmp_path / "broken"
    broken.mkdir()
    for migration in available_migrations():
        (broken / migration.path.name).write_text(migration.sql, encoding="utf-8")
    (broken / f"{len(available_migrations()) + 1:04d}_nonsense.sql").write_text(
        "ALTER TABLE profile ADD COLUMN ok TEXT;\nSELECT this_is_not_sql_at_all();\n",
        encoding="utf-8",
    )

    connection = open_database(database, KEY)
    with pytest.raises(MigrationError):
        apply_migrations(connection, database, broken)

    assert schema_version(connection) == len(available_migrations())
    connection.close()


def test_a_newer_database_is_refused(database: Path) -> None:
    """A newer Scout may have added columns this build would drop."""
    connection = migrated(database)
    connection.execute("UPDATE profile SET schema_version = 99 WHERE id = 1")

    with pytest.raises(MigrationError, match="newer Scout"):
        apply_migrations(connection, database)
    connection.close()


def test_a_gap_in_the_versions_is_refused(tmp_path: Path) -> None:
    (tmp_path / "0001_initial.sql").write_text("SELECT 1;\n", encoding="utf-8")
    (tmp_path / "0003_later.sql").write_text("SELECT 1;\n", encoding="utf-8")

    with pytest.raises(MigrationError, match="without gaps"):
        available_migrations(tmp_path)


def test_a_badly_named_migration_is_refused(tmp_path: Path) -> None:
    (tmp_path / "first.sql").write_text("SELECT 1;\n", encoding="utf-8")

    with pytest.raises(MigrationError, match="NNNN"):
        available_migrations(tmp_path)


def test_migration_0001_is_the_schema_in_the_spec() -> None:
    """If the spec changes, this fails and the migration has to follow it."""
    spec = Path("docs/specs/06-data-model.md").read_text(encoding="utf-8")
    sql = (MIGRATIONS_DIR / "0001_initial.sql").read_text(encoding="utf-8")

    for table in ("profile", "settings", "providers", "actions", "memory_vectors"):
        assert f"CREATE TABLE {table}" in sql or f"CREATE VIRTUAL TABLE {table}" in sql
        assert table in spec


# The key


def test_the_key_is_created_once_and_reused(credential_store: InMemoryKeyring) -> None:
    first = ensure_database_key()
    second = ensure_database_key()

    assert first == second
    assert credential_store.store[(SERVICE_NAME, DATABASE_KEY_REF)] == first


def test_the_key_is_256_bits_of_hex(credential_store: InMemoryKeyring) -> None:
    key = ensure_database_key()

    assert len(key) == 64
    assert int(key, 16) >= 0


def test_two_keys_are_not_the_same(credential_store: InMemoryKeyring) -> None:
    first = ensure_database_key()
    credential_store.store.clear()

    assert ensure_database_key() != first


def test_the_created_key_opens_a_database(
    credential_store: InMemoryKeyring, database: Path
) -> None:
    connection = open_database(database, ensure_database_key())
    apply_migrations(connection, database)
    connection.close()

    with connect(database, ensure_database_key()) as reopened:
        assert schema_version(reopened) >= 1


def test_the_key_itself_is_never_logged(credential_store: InMemoryKeyring) -> None:
    with structlog.testing.capture_logs() as logs:
        key = ensure_database_key()

    assert all(key not in repr(entry) for entry in logs)


# The data folder (T2.1)


def test_opening_the_store_locks_the_data_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, credential_store: InMemoryKeyring
) -> None:
    """The backups a migration writes land in this folder, so it is locked down
    before the file is opened rather than after."""
    locked: list[Path] = []

    def record(folder: Path) -> bool:
        locked.append(folder)
        return True

    monkeypatch.setattr("scout.store.restrict_to_user", record)
    database = tmp_path / "data" / "scout.db"

    with open_store(database) as connection:
        assert schema_version(connection) == len(available_migrations())

    assert locked == [database.parent]
