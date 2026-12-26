"""Retention clean-up (T2.1, T2.26).

`06-data-model.md` §2 gives a window per kind of data, and says clean-up is the
Store module's job. This is it: it runs once at start-up and once a day after
that.

The windows are defaults. The user may change them in settings, under the keys
in `WINDOW_KEYS`; the spec names no keys, so these are Scout's, and a window of
``None`` means forever — which is what "7 days to forever" asks for at the far
end.

Two orderings matter, and both come from foreign keys rather than from policy:

- Actions are kept twice as long as the commands that caused them, and
  `actions.command_id` is a foreign key with no cascade. So a command is
  removed only once it has no actions left. A command with actions therefore
  ages out at the audit window, not the conversation window — the gap
  `06-data-model.md` left open, answered the only way that keeps the audit log
  intact.
- Deleting a session cascades to its messages and commands, so sessions go last
  and only when nothing of theirs is left.

Memories and tasks are kept until the user deletes them. The only thing taken
from `memories` here is a row whose `expires_at` has passed, which the user set
themselves.
"""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final

from scout.log import get_logger
from scout.store.connection import Connection
from scout.store.repositories import Store

__all__ = [
    "CleanUp",
    "RetentionJob",
    "Windows",
    "clean_up",
    "empty_cache",
    "windows_from_settings",
]

log = get_logger(__name__)

DAY: Final = timedelta(days=1)
CLEAN_UP_INTERVAL: Final = timedelta(days=1)

WINDOW_KEYS: Final = {
    "conversations_days": "retention.conversations_days",
    "actions_days": "retention.actions_days",
    "metrics_days": "retention.metrics_days",
    "logs_days": "retention.logs_days",
}
"""Settings keys for the windows below. `06-data-model.md` lists no key names;
these are Scout's, and they are the open question in that spec's own list."""


@dataclass(frozen=True, slots=True)
class Windows:
    """How long each kind of data is kept, in days. `None` means forever."""

    conversations_days: int | None = 90
    actions_days: int | None = 180
    memories_days: None = None  # until deleted; only `expires_at` applies
    tasks_days: None = None  # until deleted
    metrics_days: int | None = 365
    logs_days: int | None = 14
    backups_days: int = 14
    """Copies made before a migration. No setting: see `_expire_backups`."""

    def cutoff(self, days: int | None, now: datetime) -> datetime | None:
        return None if days is None else now - timedelta(days=days)


@dataclass(slots=True)
class CleanUp:
    """What one run removed."""

    actions: int = 0
    messages: int = 0
    commands: int = 0
    sessions: int = 0
    memories: int = 0
    metrics: int = 0
    log_files: int = 0
    backups: int = 0
    cache_files: int = 0
    at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def total(self) -> int:
        return (
            self.actions
            + self.messages
            + self.commands
            + self.sessions
            + self.memories
            + self.metrics
            + self.log_files
            + self.backups
            + self.cache_files
        )


def windows_from_settings(connection: Connection) -> Windows:
    """The user's windows, falling back to the defaults for anything unset."""
    settings = Store(connection).settings
    defaults = Windows()
    values: dict[str, int | None] = {}
    for name, key in WINDOW_KEYS.items():
        stored = settings.value(key, getattr(defaults, name))
        values[name] = _days(stored, name)
    return Windows(
        conversations_days=values["conversations_days"],
        actions_days=values["actions_days"],
        metrics_days=values["metrics_days"],
        logs_days=values["logs_days"],
    )


def _days(stored: object, name: str) -> int | None:
    """Read one window from settings, falling back rather than failing.

    A settings table is editable, and a window that is not a number is a
    setting someone typed by hand. Keeping the default is the safe reading:
    the wrong alternative deletes data on the strength of a typo.
    """
    if stored is None:
        return None
    fallback: int | None = getattr(Windows(), name)
    if isinstance(stored, bool) or not isinstance(stored, int | float | str):
        log.warning("store.retention_window_ignored", setting=name)
        return fallback
    try:
        return int(stored)
    except ValueError:
        log.warning("store.retention_window_ignored", setting=name)
        return fallback


def clean_up(
    connection: Connection,
    *,
    windows: Windows | None = None,
    logs_dir: Path | None = None,
    data_dir: Path | None = None,
    now: datetime | None = None,
) -> CleanUp:
    """Remove everything past its window, in foreign-key order.

    Args:
        connection: An open, migrated database.
        windows: The retention windows. Read from settings when omitted.
        logs_dir: Where the rotated log files are. Skipped when omitted.
        data_dir: Where the copies of the database are. Skipped when omitted.
        now: The moment to measure from, for tests.

    Returns:
        A count per kind of data.
    """
    moment = now or datetime.now(UTC)
    limits = windows or windows_from_settings(connection)
    removed = _expire_rows(connection, limits, moment)
    _expire_files(removed, limits, logs_dir, data_dir, moment)
    _report(removed)
    return removed


def _expire_rows(connection: Connection, limits: Windows, moment: datetime) -> CleanUp:
    """The database half, which belongs to the thread that opened the connection."""
    store = Store(connection)
    removed = CleanUp(at=moment)

    audit_cutoff = limits.cutoff(limits.actions_days, moment)
    if audit_cutoff is not None:
        removed.actions = store.actions.expire(audit_cutoff)

    talk_cutoff = limits.cutoff(limits.conversations_days, moment)
    if talk_cutoff is not None:
        stamp = talk_cutoff.isoformat()
        removed.messages = store.messages.delete_where("created_at < ?", (stamp,))
        # Only commands with nothing left in the audit log: see the docstring.
        removed.commands = store.commands.delete_where(
            "created_at < ? AND id NOT IN (SELECT command_id FROM actions)", (stamp,)
        )
        removed.sessions = store.sessions.delete_where(
            "started_at < ? "
            "AND id NOT IN (SELECT session_id FROM messages) "
            "AND id NOT IN (SELECT session_id FROM commands)",
            (stamp,),
        )

    # Expiry the user set on a memory. Nothing else takes a memory away.
    for memory in store.memories.expired(moment):
        store.forget_memory(memory.id)
        removed.memories += 1

    metrics_cutoff = limits.cutoff(limits.metrics_days, moment)
    if metrics_cutoff is not None:
        removed.metrics = store.metrics.expire(metrics_cutoff.date().isoformat())
    return removed


def _expire_files(
    removed: CleanUp,
    limits: Windows,
    logs_dir: Path | None,
    data_dir: Path | None,
    moment: datetime,
) -> None:
    """The half on disk, which any thread may do."""
    if logs_dir is not None and limits.logs_days is not None:
        removed.log_files = _expire_logs(logs_dir, limits.logs_days, moment)
    if data_dir is not None:
        removed.backups = _expire_backups(data_dir, limits, moment)


def _expire_backups(data_dir: Path, limits: Windows, now: datetime) -> int:
    """Delete copies of the database older than two weeks.

    Or older than the conversations the user keeps, if that is sooner: a copy
    holds every row that was there when it was made, so one kept for longer
    would keep what the live file has already let go.
    """
    days = min(limits.backups_days, limits.conversations_days or limits.backups_days)
    # The age is in the name. The file's own time is the database's, from
    # before it was copied.
    oldest = (now - timedelta(days=days)).strftime("%Y%m%dT%H%M%SZ")
    removed = 0
    for path in sorted(data_dir.glob("*.bak")):
        stamp = path.name.split(".")[-2]
        if stamp >= oldest:
            continue
        try:
            path.unlink()
        except OSError as exc:
            log.debug("store.backup_kept", file=path.name, problem=exc)
            continue
        removed += 1
    return removed


def _report(removed: CleanUp) -> None:
    log.info(
        "store.retention_ran",
        actions=removed.actions,
        messages=removed.messages,
        commands=removed.commands,
        sessions=removed.sessions,
        memories=removed.memories,
        metrics=removed.metrics,
        log_files=removed.log_files,
        backups=removed.backups,
    )


def _expire_logs(logs_dir: Path, days: int, now: datetime) -> int:
    """Delete rotated log files older than the window.

    The live file is left alone whatever its age: it is open, and its age is
    the age of its first line rather than its last.
    """
    if not logs_dir.is_dir():
        return 0

    cutoff = (now - timedelta(days=days)).timestamp()
    removed = 0
    for path in sorted(logs_dir.glob("*.log*")):
        # `scout.log` is the live file, whatever its modification time says.
        if path.suffix == ".log":
            continue
        if path.stat().st_mtime >= cutoff:
            continue
        try:
            path.unlink()
        except OSError as exc:  # a file the writer still holds
            log.debug("store.log_kept", file=path.name, problem=str(exc))
            continue
        removed += 1
    return removed


def empty_cache(cache_dir: Path) -> int:
    """Empty the screenshot cache. `06-data-model.md` §1: on start, and after use.

    Called at start-up rather than only after each request, because a core that
    was killed mid-request leaves a screenshot behind, and that is exactly the
    file the user would least like kept.
    """
    if not cache_dir.is_dir():
        return 0

    removed = 0
    for path in sorted(cache_dir.iterdir()):
        if path.is_file():
            try:
                path.unlink()
            except OSError as exc:
                log.debug("store.cache_kept", file=path.name, problem=str(exc))
                continue
            removed += 1
    if removed:
        log.info("store.cache_emptied", files=removed)
    return removed


class RetentionJob:
    """Runs the clean-up at start-up and once a day after that.

    An asyncio task rather than a scheduler: the scheduler is T2.16, and this
    has one job at one interval. It swallows its own failures on purpose —
    retention is housekeeping, and a locked file should not take the core down
    with it.
    """

    def __init__(
        self,
        connection: Connection,
        *,
        logs_dir: Path | None = None,
        data_dir: Path | None = None,
        interval: timedelta = CLEAN_UP_INTERVAL,
    ) -> None:
        self._connection = connection
        self._logs_dir = logs_dir
        self._data_dir = data_dir
        self._interval = interval
        self._task: asyncio.Task[None] | None = None
        self.last: CleanUp | None = None

    async def run_once(self) -> CleanUp:
        """Clean up now, and remember what happened.

        Two halves, deliberately: the rows go on this thread, because a SQLite
        connection cannot be used from another one, and the files go in a
        worker thread, because nothing ties them to this one.
        """
        moment = datetime.now(UTC)
        limits = windows_from_settings(self._connection)
        removed = _expire_rows(self._connection, limits, moment)
        await asyncio.to_thread(
            _expire_files, removed, limits, self._logs_dir, self._data_dir, moment
        )
        _report(removed)
        self.last = removed
        return removed

    async def start(self) -> None:
        """Run once immediately, then once per interval."""
        if self._task is not None:
            return
        self._task = asyncio.create_task(self._loop(), name="scout.retention")

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is None:
            return
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    async def _loop(self) -> None:
        while True:
            try:
                await self.run_once()
            except Exception as exc:  # noqa: BLE001 - housekeeping never stops the core
                log.warning("store.retention_failed", problem=exc)
            await asyncio.sleep(self._interval.total_seconds())
