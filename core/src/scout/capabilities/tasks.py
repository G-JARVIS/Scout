"""Tasks and reminders, over the `tasks` table (T2.15).

`F14-tasks-and-reminders.md`. The plugin is phrases and sentences; this is
where a task becomes a row, and three rules from the spec live here.

**A time is resolved once, at creation** (§4.2). The row keeps the instant, not
the words, so a reminder cannot drift with the phrase that made it -- and
`remind_at` coming back as None after a time was asked for is how the plugin
knows to say it could not read one (§4.3).

**Nothing is deleted** (§4.6, §7). Completing sets `completed_at` and leaves
the row; cancelling sets the status. Retention keeps tasks "until deleted",
which for v0.2 means the clean-up job never touches them.

**The title never reaches a log** (§7). It is the user's own words about their
life, it is already in the encrypted database, and INFO gets the id and the
fact that something happened.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Final
from uuid import uuid4

from scout.log import get_logger
from scout.store import Connection, Store
from scout.store.models import Task
from scout.when import DEFAULT_ZONE, resolve

__all__ = ["OPEN", "StoredTasks"]

log = get_logger(__name__)

OPEN: Final = "open"
DONE: Final = "done"
CANCELLED: Final = "cancelled"


class StoredTasks:
    """The `tasks` scope's API: add, list, complete, cancel."""

    def __init__(
        self,
        connection: Connection,
        *,
        zone: str = DEFAULT_ZONE,
        clock: Callable[[], datetime] | None = None,
        changed: Callable[[Task], Awaitable[None]] | None = None,
    ) -> None:
        """
        Args:
            connection: The open store.
            zone: The user's time zone, from `settings.timezone`.
            clock: What "now" means. Injected so that a test can resolve "at
                six" against a fixed moment rather than against the test's own
                wall clock, which is the only way to assert the result.
            changed: Called with the row after anything changes it. The
                scheduler and the panel both need to hear about a task the
                moment it exists, and neither belongs in here: this knows how
                a task is stored, not what else happens because of one (T2.16).
        """
        self._store = Store(connection)
        self._zone = zone
        self._clock = clock or (lambda: datetime.now(UTC))
        self._changed = changed

    @property
    def zone(self) -> str:
        return self._zone

    def now(self) -> datetime:
        """The clock the times were resolved against.

        A plugin reads "now" from here rather than from `datetime.now`, so that
        the time a reply reads back is measured from the same moment that
        resolved it. The two drifting apart is how "today at 6 pm" became "on
        14 March at 6 pm" the first time this ran under a test clock.
        """
        return self._clock()

    async def add(
        self,
        title: str,
        *,
        notes: str | None = None,
        due_at: str | None = None,
        remind_at: str | None = None,
    ) -> Task:
        """Keep a task, with the times it names resolved against now."""
        now = self._clock()
        row = Task(
            id=str(uuid4()),
            title=" ".join(title.split()),
            notes=notes,
            due_at=self._when(due_at, now),
            remind_at=self._when(remind_at, now),
            created_at=now,
        )
        self._store.tasks.add(row)
        log.info(
            "tasks.added",
            task_id=row.id,
            reminder=row.remind_at is not None,
            asked_for_one=remind_at is not None,
        )
        await self._announce(row)
        return row

    async def listed(self, status: str = OPEN) -> list[Task]:
        """The tasks with this status, the soonest reminder first."""
        if status == OPEN:
            return self._store.tasks.open_tasks()
        return self._store.tasks.where("status = ? ORDER BY created_at DESC", (status,))

    async def complete(self, task_id: str) -> Task | None:
        """Mark one done. None when there is no open task with that id."""
        return await self._finish(task_id, DONE)

    async def cancel(self, task_id: str) -> Task | None:
        """Cancel one. None when there is no open task with that id."""
        return await self._finish(task_id, CANCELLED)

    async def _finish(self, task_id: str, status: str) -> Task | None:
        row = self._close(task_id, status)
        if row is not None:
            await self._announce(row)
        return row

    async def _announce(self, row: Task) -> None:
        if self._changed is not None:
            await self._changed(row)

    def _close(self, task_id: str, status: str) -> Task | None:
        row = self._store.tasks.get(task_id)
        if row is None or row.status != OPEN:
            # A task that is already done or cancelled is not an error to
            # report twice: the plugin says it could not find an open one.
            log.info("tasks.not_open", task_id=task_id, wanted=status)
            return None
        finished = self._clock()
        self._store.tasks.update(
            task_id,
            status=status,
            completed_at=finished if status == DONE else None,
        )
        log.info("tasks.closed", task_id=task_id, status=status)
        return row.model_copy(
            update={"status": status, "completed_at": finished if status == DONE else None}
        )

    def _when(self, value: str | None, now: datetime) -> datetime | None:
        if not value:
            return None
        return resolve(value, now=now, zone=self._zone)
