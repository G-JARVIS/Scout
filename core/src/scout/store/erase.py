"""What "delete everything" removes besides the rows (T2.72).

`transfer.delete_all` empties the tables. The user's words are in other places
too: a copy of the database from before each upgrade, the logs, a screenshot
that was never cleaned up, and pages of the database file itself that nothing
points at any more. So the files go as well, and then the key they were
encrypted with, which leaves whatever the disk still holds unreadable.

It happens in two steps, because Windows will not delete a file that is open.
The rows go while Scout is running, so that nothing is left to read however the
rest turns out; the files go once the database is closed, and Scout stops.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from scout.config.paths import AppPaths
from scout.config.secrets import SecretStoreError, delete_secret
from scout.log import get_logger
from scout.store.connection import Connection
from scout.store.keys import DATABASE_KEY_REF

__all__ = ["erase_files", "erase_keys", "erase_talk_since"]

log = get_logger(__name__)


def erase_talk_since(connection: Connection, since: datetime) -> int:
    """Remove what was said since a moment, for "forget the last hour".

    A command that did something is kept without its words: the audit log is
    append-only and its rows point at the command (`06-data-model.md` §6).
    """
    stamp = since.isoformat()
    messages = connection.execute("DELETE FROM messages WHERE created_at >= ?", (stamp,)).rowcount
    commands = connection.execute(
        "DELETE FROM commands WHERE created_at >= ? "
        "AND id NOT IN (SELECT command_id FROM actions) "
        "AND id NOT IN (SELECT command_id FROM feedback)",
        (stamp,),
    ).rowcount
    connection.execute("UPDATE commands SET transcript = '' WHERE created_at >= ?", (stamp,))
    log.info("store.talk_erased", messages=messages, commands=commands)
    return int(messages) + int(commands)


def erase_keys(refs: Iterable[str]) -> list[str]:
    """Delete these Credential Manager entries. Returns the ones that are left."""
    left = []
    for ref in sorted(set(refs)):
        try:
            delete_secret(ref)
        except SecretStoreError:
            left.append(ref)
    return left


def erase_files(paths: AppPaths, *, database_closed: bool) -> list[str]:
    """Delete every file that holds something of the user's.

    Not the speech models, which are the same on every computer; not the
    plugins the user put in their folder, which are theirs and are no longer
    approved; and not `config.toml`, which holds no more than the settings.

    Args:
        paths: Scout's folders.
        database_closed: Whether the database and the log may go as well. They
            are open for as long as Scout is running.

    Returns:
        The names of the files that would not go.
    """
    doomed = [*paths.cache_dir.rglob("*"), *paths.data_dir.glob("*.bak")]
    doomed += [path for path in paths.logs_dir.glob("*") if path.suffix != ".log"]
    # Signed-in cookies are in here (F20 AC10). The window is closed first.
    doomed += paths.browser_dir.rglob("*")
    if database_closed:
        # With `-wal` and `-shm`, which hold rows of their own.
        doomed += [*paths.data_dir.glob(f"{paths.database.name}*"), *paths.logs_dir.glob("*")]

    left = []
    for path in dict.fromkeys(doomed):
        if not path.is_file():
            continue
        try:
            path.unlink(missing_ok=True)
        except OSError as error:
            log.warning("store.file_left", file=path.name, problem=error)
            left.append(path.name)

    if database_closed and not paths.database.exists():
        # Only once the file is gone: a database without its key is a Scout
        # that cannot start.
        left += erase_keys([DATABASE_KEY_REF])
    return left
