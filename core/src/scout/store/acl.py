"""User-only permissions on Scout's data folder (T2.1).

`06-data-model.md` §1 and §8: the data folder is readable by the user only.
Encryption already means another account cannot read the database's contents,
but the folder also holds the migration backups and, beside it, the cache of
screenshots — and "another account cannot read it" is worth having without
relying on the key alone.

Windows gives a new folder under ``%LOCALAPPDATA%`` an ACL inherited from the
profile, which is usually the user plus SYSTEM and Administrators. That is not
user-only, so the inherited entries are replaced: the inheritance is broken and
one entry is granted back, to the account Scout is running as.

This is best-effort by design. A locked-down machine, a redirected profile or a
policy-managed folder can refuse the change, and Scout starting is worth more
than Scout starting with the ACL it wanted; the attempt and its outcome are
logged either way.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Final

from scout.log import get_logger

__all__ = ["AclError", "current_account", "restrict_to_user"]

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


def restrict_to_user(folder: Path) -> bool:
    """Give the current account sole access to `folder` and everything under it.

    Args:
        folder: The directory to lock down. Must already exist.

    Returns:
        True when the permissions were changed, False when this platform or
        this machine would not do it. Never raises: see the module docstring.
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
    command = [
        str(ICACLS),
        str(folder),
        "/inheritance:r",
        "/grant:r",
        f"{account}:(OI)(CI)F",
        "/Q",
    ]
    try:
        completed = subprocess.run(  # noqa: S603 - a fixed program, arguments not from input
            command,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("store.acl_failed", folder=str(folder), problem=str(exc))
        return False

    if completed.returncode != 0:
        # The output names the path and the Windows error, neither of which is
        # user data, so it is safe to log.
        log.warning(
            "store.acl_failed",
            folder=str(folder),
            code=completed.returncode,
            detail=completed.stderr.strip()[:200],
        )
        return False

    log.info("store.acl_set", folder=str(folder), account_known=True)
    return True
