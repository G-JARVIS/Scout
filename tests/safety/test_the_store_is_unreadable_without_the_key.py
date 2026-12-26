"""Local data theft (`04-security-privacy.md` §3).

The example in the table is "another app or person reads the database", and the
control is three things: the file is encrypted with SQLCipher, the key lives in
Windows Credential Manager, and the folder is the user's own. The first two are
testable here; the third is an ACL, and `tests/unit/test_acl.py` holds it.

What makes this a safety test rather than a store test is the direction: these
assert what somebody *without* the key gets, which is the question a stolen
laptop asks.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from scout.config import secrets
from scout.store import apply_migrations, keys, open_database
from scout.store.connection import DatabaseKeyError

KEY = "4" * 64
WRONG = "5" * 64


@pytest.fixture
def database(tmp_path: Path, credential_store: object) -> Path:
    path = tmp_path / "data" / "scout.db"
    connection = open_database(path, KEY)
    apply_migrations(connection, path)
    connection.execute(
        "INSERT INTO memories (id, kind, content, importance, pinned, created_at) "
        "VALUES ('m1', 'fact', 'my bank is on the corner', 3, 0, '2026-12-26T00:00:00Z')"
    )
    connection.commit()
    connection.close()
    return path


def test_the_file_on_disk_is_not_a_database_anyone_can_open(database: Path) -> None:
    """Not "the rows are hidden": the file does not read as SQLite at all."""
    head = database.read_bytes()[:16]

    assert not head.startswith(b"SQLite format 3")


def test_what_was_written_is_not_in_the_bytes(database: Path) -> None:
    """The plainest check there is, and the one a person actually wants.

    A memory is a sentence about the user's life. Searching the file for it is
    what somebody with the laptop and no key would try first.
    """
    assert b"my bank is on the corner" not in database.read_bytes()


def test_sqlite_itself_cannot_read_it(database: Path) -> None:
    plain = sqlite3.connect(database)
    try:
        with pytest.raises(sqlite3.DatabaseError):
            plain.execute("SELECT content FROM memories").fetchall()
    finally:
        plain.close()


def test_the_wrong_key_reads_nothing(database: Path) -> None:
    """A near miss is a miss, and it fails at the door.

    `open_database` reads a page to check the key rather than waiting for the
    first query, so a wrong key never reaches a cursor at all -- which is why
    this raises where the test was written expecting a failed `SELECT`.
    """
    with pytest.raises(DatabaseKeyError, match="the key is wrong"):
        open_database(database, WRONG)


def test_the_right_key_still_reads_it(database: Path) -> None:
    """The counterpart, so that the four tests above cannot pass by breaking it."""
    connection = open_database(database, KEY)
    try:
        rows = [tuple(row) for row in connection.execute("SELECT content FROM memories")]
    finally:
        connection.close()

    assert rows == [("my bank is on the corner",)]


def test_the_key_comes_from_the_credential_manager_and_nowhere_else() -> None:
    """`scout.store.keys` reads the keyring, and has no other source.

    Read from the source rather than mocked: a fallback that reads an
    environment variable or a file would be invisible to a test that only
    checks the happy path, and it is exactly what a hurried fix adds.
    """
    source = Path(keys.__file__).read_text(encoding="utf-8")

    assert "read_secret" in source
    assert "environ" not in source
    assert "open(" not in source
    assert "read_text" not in source


def test_a_secret_is_never_written_anywhere_but_the_keyring() -> None:
    source = Path(secrets.__file__).read_text(encoding="utf-8")

    assert "keyring.set_password" in source
    assert "write_text" not in source
    assert "environ[" not in source
