"""Reminders that fire, and that survive a restart (T2.16).

`F14-tasks-and-reminders.md` §4.4 and §4.5. The time a reminder was set for
lives in its `tasks` row, and this module is the part that turns rows into
frames at the right moment.

**Why not `asyncio.sleep`.** A sleeping task is lost when the core exits, and a
reminder lost that way is one the user is never told about -- they asked at
nine for six o'clock, Scout restarted at noon, and six o'clock simply does not
happen. So every open reminder is read back from the table on start, and the
ones whose time has already gone fire once, labelled late (§4.5): "a missed
reminder said nothing is worse than a late one".

**Missed means nobody was told**, not only that Scout was off. The core is up
before the shell has connected, and stays up while a shell restarts, and a
frame sent then goes nowhere. So a reminder counts as fired when `send` says it
was delivered, and is kept for the next connection when it was not (T2.56).

**What it sends and no more.** `reminder.fired` carries the task id, the title
and whether it is late. §6 is explicit that the notification carries the title
and nothing else, because a notification is visible to anyone looking at the
screen -- and §7 keeps the title out of the log, which is why INFO here is an
id and a flag.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Final
from uuid import UUID

# APScheduler ships no type information, and writing stubs for two classes
# would be a worse lie than this: every use of it below is one call.
from apscheduler.schedulers.asyncio import AsyncIOScheduler  # type: ignore[import-untyped]
from apscheduler.triggers.date import DateTrigger  # type: ignore[import-untyped]

from scout.ipc import messages as m
from scout.ipc.protocol import Frame
from scout.log import get_logger
from scout.store import Connection
from scout.store.models import Task
from scout.store.repositories import Store

__all__ = ["Reminders"]

log = get_logger(__name__)

Send = Callable[[Frame], Awaitable[bool]]
"""Reaches the shell, and says whether there was one to reach."""

OPEN: Final = "open"


class Reminders:
    """The reminders of every open task, waiting for their moment."""

    def __init__(
        self,
        connection: Connection,
        *,
        send: Send,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        """
        Args:
            connection: The open store, to read the reminders back from.
            send: How to reach the shell.
            clock: What "now" means, for deciding which reminders were missed.
        """
        self._store = Store(connection)
        self._send = send
        self._clock = clock or (lambda: datetime.now(UTC))
        self._scheduler = AsyncIOScheduler(timezone="UTC")
        #: Title and time of each reminder that passed unheard, by task id.
        self._missed: dict[str, tuple[str, datetime]] = {}

    @property
    def pending(self) -> list[str]:
        """The ids of the tasks with a reminder still waiting to fire."""
        if not self._scheduler.running:
            return []
        return [str(job.id) for job in self._scheduler.get_jobs()]

    async def start(self) -> None:
        """Read every open reminder back. The missed ones wait to be delivered.

        They are not fired from here: this runs before the shell has connected,
        and `deliver_missed` is for when it has.
        """
        if not self._scheduler.running:
            self._scheduler.start()

        for row in self._store.tasks.open_tasks():
            if row.remind_at is None:
                continue
            if row.remind_at <= self._clock():
                self._missed[row.id] = (row.title, row.remind_at)
            else:
                self.schedule(row)

        log.info("reminders.loaded", waiting=len(self.pending), missed=len(self._missed))

    async def deliver_missed(self) -> None:
        """Fire the reminders nobody has heard yet, labelled late (§4.5).

        Called each time the shell connects. Each is delivered once: it is
        taken off the list before it is sent, so two connections in quick
        succession cannot both send it, and `_fire` puts it back if it did not
        arrive.
        """
        for task_id in list(self._missed):
            missed = self._missed.pop(task_id, None)
            if missed is not None:
                await self._fire(task_id, *missed, late=True)

    def schedule(self, task: Task) -> None:
        """Keep this task's reminder, replacing any it already had.

        Replacing rather than adding: a task whose time was changed is one
        reminder, and two jobs for one row would tell the user twice.
        """
        if task.remind_at is None or task.status != OPEN:
            return
        self._missed.pop(task.id, None)
        self._scheduler.add_job(
            self._fire,
            DateTrigger(run_date=task.remind_at),
            args=[task.id, task.title, task.remind_at],
            id=task.id,
            replace_existing=True,
            # However late it is: a reminder that fires a minute after the
            # laptop woke up is still the reminder the user asked for, and
            # APScheduler's default is to drop one that is a second late.
            misfire_grace_time=None,
        )

    def cancel(self, task_id: str) -> None:
        """Drop a reminder, for a task that was completed or cancelled."""
        self._missed.pop(task_id, None)
        if self._scheduler.running and self._has(task_id):
            self._scheduler.remove_job(task_id)

    async def stop(self) -> None:
        """Stop firing. Nothing is written down: the rows already hold it."""
        if self._scheduler.running:
            self._scheduler.shutdown(wait=False)

    def _has(self, task_id: str) -> bool:
        return self._scheduler.get_job(task_id) is not None

    async def _fire(
        self, task_id: str, title: str, remind_at: datetime, *, late: bool = False
    ) -> None:
        delivered = await self._send(
            m.ReminderFired(
                payload=m.ReminderFiredPayload(
                    task_id=UUID(task_id),
                    title=title,
                    remind_at=remind_at.isoformat(),
                    late=late,
                )
            )
        )
        # The id and the fact, never the title (§7).
        if not delivered:
            self._missed[task_id] = (title, remind_at)
            log.info("reminder.kept", task_id=task_id)
            return
        log.info("reminder.fired", task_id=task_id, late=late)
