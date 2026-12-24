"""User-only permissions on Scout's data folder (T2.1).

`06-data-model.md` §1 and §8: the data folder is readable by the user only.
Encryption already means another account cannot read the database's contents,
but the folder also holds the migration backups and, beside it, the cache of
screenshots -- and "another account cannot read it" is worth having without
relying on the key alone.

Doing that takes two steps, not one. Breaking inheritance (``/inheritance:r``)
removes the entries a folder *inherited* from the profile, which is usually all
of them on a developer's machine. It does nothing to an entry written directly
on the folder, and those exist: a build agent's temporary directory carries
SYSTEM, Administrators and OWNER RIGHTS explicitly. So the entries are read back
afterwards and anything that is not this account is removed by name.

`restrict_to_user` therefore reports what it achieved rather than what it
attempted: True only when the folder's access list is this account and nothing
else.

This is best-effort by design. A locked-down machine, a redirected profile or a
policy-managed folder can refuse the change, and Scout starting is worth more
than Scout starting with the permissions it wanted; the attempt and its outcome
are logged either way.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Final

from scout.log import get_logger

__all__ = [
    "ICACLS",
    "AclError",
    "current_account",
    "granted_principals",
    "restrict_to_user",
]

log = get_logger(__name__)

ICACLS: Final = Path(os.environ.get("SYSTEMROOT", "C:/Windows")) / "System32" / "icacls.exe"
TIMEOUT_SECONDS: Final = 20.0


class AclError(Exception):
    """The permissions could not be read or changed."""


def current_account() -> str | None:
    """The account Scout is running as, as ``DOMAIN\\user`` where it is known."""
    user = os.environ.get("USERNAME")
    if not user:
        return None
    domain = os.environ.get("USERDOMAIN")
    return f"{domain}\\{user}" if domain else user


def _icacls(*arguments: str) -> subprocess.CompletedProcess[str] | None:
    """Run icacls, or return None when it could not be run at all."""
    try:
        return subprocess.run(  # noqa: S603 - a fixed program; no argument comes from input
            [str(ICACLS), *arguments],
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("store.acl_failed", problem=str(exc))
        return None


def granted_principals(path: Path) -> list[str]:
    """Every account named in the path's access list.

    icacls prints the path, then one ``PRINCIPAL:(flags)`` per entry, the first
    on the same line as the path. Only the name is read; the flags are not
    parsed, because the question here is *who*, and a principal with any entry
    at all is one too many.
    """
    completed = _icacls(str(path))
    if completed is None or completed.returncode != 0:
        return []

    principals: list[str] = []
    for index, line in enumerate(completed.stdout.splitlines()):
        entry = line.removeprefix(str(path)).strip() if index == 0 else line.strip()
        marker = entry.find(":(")
        if marker > 0:
            principals.append(entry[:marker])
    return principals


def restrict_to_user(folder: Path) -> bool:
    """Give the current account sole access to `folder` and everything under it.

    Args:
        folder: The directory to lock down. Must already exist.

    Returns:
        True when the folder's access list is this account alone; False when
        this platform, this machine or this folder would not allow it. Never
        raises: see the module docstring.
    """
    if os.name != "nt":
        log.debug("store.acl_skipped", reason="not windows", folder=str(folder))
        return False
    if not folder.is_dir():
        log.debug("store.acl_skipped", reason="no folder", folder=str(folder))
        return False

    account = current_account()
    if account is None:
        log.warning("store.acl_skipped", reason="no account in the environment")
        return False

    # /inheritance:r drops the entries inherited from the profile; /grant:r
    # replaces any entry for this account rather than adding a second one.
    # (OI)(CI)F: full control, inherited by the files and folders inside.
    #
    # Deliberately not /T. Applied recursively, `/inheritance:r` strips each
    # existing child's inherited entries, and `(OI)(CI)` is a container flag
    # that icacls will not put on a file -- which leaves the database with an
    # empty access list and locks Scout out of its own data. Windows propagates
    # an inheritable entry to the children by itself, which is what we want.
    granted = _icacls(str(folder), "/inheritance:r", "/grant:r", f"{account}:(OI)(CI)F", "/Q")
    if granted is None or granted.returncode != 0:
        _report(folder, granted)
        return False

    for principal in granted_principals(folder):
        if principal.casefold() == account.casefold():
            continue
        # Removed by name, because an entry written directly on the folder
        # survives /inheritance:r. `/remove` takes both grants and denials.
        removed = _icacls(str(folder), "/remove", principal, "/Q")
        if removed is None or removed.returncode != 0:
            _report(folder, removed)

    remaining = granted_principals(folder)
    alone = [name.casefold() for name in remaining] == [account.casefold()]
    log.info("store.acl_set", folder=str(folder), principals=len(remaining), user_only=alone)
    return alone


def _report(folder: Path, completed: subprocess.CompletedProcess[str] | None) -> None:
    """Log a refusal. The output names a path and a Windows error, not user data."""
    if completed is None:
        return
    log.warning(
        "store.acl_failed",
        folder=str(folder),
        code=completed.returncode,
        detail=completed.stderr.strip()[:200],
    )
