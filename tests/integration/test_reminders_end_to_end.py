"""Say it, and the reminder arrives (T2.16).

`F14-tasks-and-reminders.md` §9 asks for this in integration: create a task,
fire its reminder, complete it. The chain has four links and each one is
somewhere else -- the plugin's tool, the `tasks` row, the scheduler, the frame
the shell draws a notification from -- so a test of any single link cannot say
whether a reminder actually reaches the user.

The wiring here is the wiring `main.py` does: the capability tells whoever
built it that a row changed, and that is what schedules the reminder and sends
the panel its new list. Written out rather than imported, because what is being
tested is that those pieces fit together.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from scout.capabilities.tasks import StoredTasks
from scout.guard import Guard
from scout.ipc import messages as m
from scout.plugins import PluginHost
from scout.scheduler import Reminders
from scout.sdk import Capabilities
from scout.store import Connection, apply_migrations, open_database
from scout.store.models import Task
from scout.store.repositories import Store

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"
KEY = "e" * 64


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    return opened


class Shell:
    def __init__(self) -> None:
        self.frames: list[Any] = []

    async def send(self, frame: Any) -> bool:
        self.frames.append(frame)
        return True

    def of(self, kind: type[Any]) -> list[Any]:
        return [frame.payload for frame in self.frames if isinstance(frame, kind)]

    async def wait_for_a_reminder(self, *, seconds: float = 2.0) -> Any:
        for _ in range(int(seconds * 100)):
            fired = self.of(m.ReminderFired)
            if fired:
                return fired[0]
            await asyncio.sleep(0.01)
        raise AssertionError("no reminder arrived")


@pytest.fixture
async def wired(connection: Connection) -> Any:
    """The session, as `main.py` assembles it for tasks (T2.15 and T2.16)."""
    shell = Shell()
    reminders = Reminders(connection, send=shell.send)
    tasks: StoredTasks

    async def changed(task: Task) -> None:
        if task.status == "open":
            reminders.schedule(task)
        else:
            reminders.cancel(task.id)
        rows = await tasks.listed()
        await shell.send(
            m.TasksListed(
                payload=m.TasksListedPayload(
                    tasks=[
                        m.TaskRow(
                            task_id=UUID(row.id),
                            title=row.title,
                            remind_at=None if row.remind_at is None else row.remind_at.isoformat(),
                            status=row.status,
                        )
                        for row in rows
                    ]
                )
            )
        )

    tasks = StoredTasks(connection, changed=changed)
    host = PluginHost(Guard(), Capabilities(tasks=tasks))
    host.load(PLUGINS / "tasks")
    await reminders.start()
    yield {"host": host, "shell": shell, "reminders": reminders, "tasks": tasks}
    await reminders.stop()


async def test_a_task_said_out_loud_reminds_the_user(wired: dict[str, Any]) -> None:
    """The whole feature in one turn: the tool call, the row, the reminder."""
    shell: Shell = wired["shell"]
    soon = (datetime.now(UTC) + timedelta(milliseconds=80)).isoformat()

    _, result = await wired["host"].call(
        "tasks", "add_task", {"title": "take the dal off the heat", "remind_at": soon}
    )

    assert result is not None
    assert result.succeeded
    fired = await shell.wait_for_a_reminder()
    assert fired.title == "take the dal off the heat"
    assert fired.late is False


async def test_the_panel_hears_about_every_change(wired: dict[str, Any]) -> None:
    """§5: `tasks.listed` is sent when the list changes, so the panel never
    has to ask for it."""
    shell: Shell = wired["shell"]
    host = wired["host"]

    await host.call("tasks", "add_task", {"title": "submit the form"})
    listed = await host.call("tasks", "list_tasks", {})
    task_id = listed[1].data["ids"][0]
    await host.call("tasks", "complete_task", {"task_id": task_id})

    announcements = shell.of(m.TasksListed)
    assert len(announcements) == 2, "one for the add, one for the completion"
    assert [row.title for row in announcements[0].tasks] == ["submit the form"]
    assert announcements[1].tasks == [], "a completed task is not open"


async def test_completing_a_task_before_its_time_stops_the_reminder(
    wired: dict[str, Any],
) -> None:
    """The thing a user does most: finish the task early. A reminder that
    arrives for something already done teaches people to ignore reminders."""
    shell: Shell = wired["shell"]
    host = wired["host"]
    soon = (datetime.now(UTC) + timedelta(milliseconds=80)).isoformat()

    _, result = await host.call(
        "tasks", "add_task", {"title": "submit the form", "remind_at": soon}
    )
    assert result is not None
    await host.call("tasks", "complete_task", {"task_id": result.data["task_id"]})
    await asyncio.sleep(0.2)

    assert shell.of(m.ReminderFired) == []
    assert wired["reminders"].pending == []


async def test_a_reminder_missed_while_the_core_was_off_arrives_at_the_next_start(
    connection: Connection,
) -> None:
    """§4.5, as it actually happens: the row was written by a core that is gone,
    and nothing in this process has ever heard of it."""
    Store(connection).tasks.add(
        Task(
            id="7f3a7b3a-0000-4000-8000-000000000001",
            title="call the bank",
            remind_at=datetime.now(UTC) - timedelta(hours=6),
            created_at=datetime.now(UTC) - timedelta(hours=8),
        )
    )
    shell = Shell()
    reminders = Reminders(connection, send=shell.send)

    await reminders.start()
    await reminders.deliver_missed()
    [fired] = shell.of(m.ReminderFired)
    await reminders.stop()

    assert fired.title == "call the bank"
    assert fired.late is True
