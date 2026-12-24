"""The data folder is the user's alone (T2.1).

`06-data-model.md` §8: the Scout data folder is readable by the user only.
Encryption already covers the database's contents; this covers everything
beside it -- the migration backups, and the cache of screenshots next door.

The outcome is checked by asking Windows, not by trusting the return value:
`icacls` is what set the permissions and `icacls` is what reports them, so these
fail if the arguments ever stop meaning what they mean today. One of them does
exactly what a build agent's temporary folder does, because that is how the gap
in the first version was found: breaking inheritance removes the entries a
folder inherited, and leaves every entry written directly on it.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from scout.store.acl import ICACLS, current_account, granted_principals, restrict_to_user

windows_only = pytest.mark.skipif(os.name != "nt", reason="Windows ACLs")


def grant_to(folder: Path, principal: str) -> None:
    """Write an entry directly on the folder, the way a build agent's temp folder has one."""
    subprocess.run(  # noqa: S603 - a fixed program, and a path from tmp_path
        [str(ICACLS), str(folder), "/grant", f"{principal}:(OI)(CI)F", "/Q"],
        capture_output=True,
        text=True,
        check=True,
    )


def this_account() -> str:
    account = current_account()
    assert account is not None
    return account


@windows_only
def test_the_folder_is_granted_to_this_account(tmp_path: Path) -> None:
    folder = tmp_path / "data"
    folder.mkdir()

    assert restrict_to_user(folder) is True

    assert granted_principals(folder) == [this_account()]


@windows_only
def test_an_inherited_entry_is_removed(tmp_path: Path) -> None:
    """A new folder under the profile usually carries SYSTEM and Administrators
    by inheritance, which is not user-only."""
    folder = tmp_path / "data"
    folder.mkdir()

    restrict_to_user(folder)

    granted = granted_principals(folder)
    assert "NT AUTHORITY\\SYSTEM" not in granted
    assert "BUILTIN\\Administrators" not in granted


@windows_only
def test_an_entry_written_on_the_folder_itself_is_removed(tmp_path: Path) -> None:
    """The case breaking inheritance does not cover, and the reason for step two."""
    folder = tmp_path / "data"
    folder.mkdir()
    grant_to(folder, "BUILTIN\\Administrators")
    assert "BUILTIN\\Administrators" in granted_principals(folder)

    assert restrict_to_user(folder) is True

    assert granted_principals(folder) == [this_account()]


@windows_only
def test_a_file_created_afterwards_inherits_it(tmp_path: Path) -> None:
    folder = tmp_path / "data"
    folder.mkdir()
    restrict_to_user(folder)

    (folder / "scout.db").write_bytes(b"ciphertext")

    assert granted_principals(folder / "scout.db") == [this_account()]


@windows_only
def test_a_file_already_there_keeps_working(tmp_path: Path) -> None:
    """The first version used /T and left the database with an empty access
    list: a folder nobody may read is not a folder only the user may read."""
    folder = tmp_path / "data"
    folder.mkdir()
    database = folder / "scout.db"
    database.write_bytes(b"ciphertext")

    restrict_to_user(folder)

    assert granted_principals(database) == [this_account()]
    assert database.read_bytes() == b"ciphertext"


def test_a_folder_that_is_not_there_is_not_an_error(tmp_path: Path) -> None:
    assert restrict_to_user(tmp_path / "missing") is False


def test_another_platform_is_left_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Scout is Windows-only in v1, but the tests are not run only on Windows."""
    folder = tmp_path / "data"
    folder.mkdir()
    monkeypatch.setattr(os, "name", "posix")

    assert restrict_to_user(folder) is False


def test_an_unknown_account_is_reported_rather_than_guessed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "data"
    folder.mkdir()
    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.delenv("USERNAME", raising=False)

    assert restrict_to_user(folder) is False
