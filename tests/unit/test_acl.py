"""The data folder is the user's alone (T2.1).

`06-data-model.md` §8: the Scout data folder is readable by the user only.
Encryption already covers the database's contents; this covers everything
beside it -- the migration backups, and the cache of screenshots next door.

The outcome is checked by asking Windows, not by trusting the return value:
`icacls` is what set the permissions and `icacls` is what reports them, so the
test fails if the arguments ever stop meaning what they mean today.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from scout.store.acl import ICACLS, current_account, restrict_to_user

windows_only = pytest.mark.skipif(os.name != "nt", reason="Windows ACLs")


def permissions(folder: Path) -> str:
    """Ask Windows what the permissions are, through the same program that set them."""
    completed = subprocess.run(  # noqa: S603 - a fixed program, and a path from tmp_path
        [str(ICACLS), str(folder)], capture_output=True, text=True, check=False, shell=False
    )
    return completed.stdout


@windows_only
def test_the_folder_is_granted_to_this_account(tmp_path: Path) -> None:
    folder = tmp_path / "data"
    folder.mkdir()

    assert restrict_to_user(folder) is True

    account = current_account()
    assert account is not None
    granted = permissions(folder)
    assert account.split("\\")[-1] in granted


@windows_only
def test_nobody_else_is_left_on_it(tmp_path: Path) -> None:
    """The inherited entries are the point: a new folder under the profile
    usually carries SYSTEM and Administrators, which is not user-only."""
    folder = tmp_path / "data"
    folder.mkdir()

    restrict_to_user(folder)

    granted = permissions(folder)
    assert "NT AUTHORITY\\SYSTEM" not in granted
    assert "BUILTIN\\Administrators" not in granted


@windows_only
def test_a_file_created_afterwards_inherits_it(tmp_path: Path) -> None:
    folder = tmp_path / "data"
    folder.mkdir()
    restrict_to_user(folder)

    (folder / "scout.db").write_bytes(b"ciphertext")

    granted = permissions(folder / "scout.db")
    assert "NT AUTHORITY\\SYSTEM" not in granted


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
