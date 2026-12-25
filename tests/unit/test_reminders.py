"""Reminders fire, including the ones Scout slept through (T2.16).

`F14-tasks-and-reminders.md` §4.4 and §4.5. Two of its rules are the reason
this is a module rather than an `asyncio.sleep`:

**A reminder survives a restart.** The time lives in the `tasks` row, not in a
sleeping task, so every open reminder is read back from the table when the core
starts. A sleeping task is lost the moment Scout exits, and a reminder lost that
way is one the user never hears about at all.

**A reminder whose time passed while Scout was off fires once, labelled late**
-- §4.5, in its own words, "because a missed reminder said nothing is worse than
a late one".

The times here are small real offsets rather than a fake clock: the scheduler's
job is to fire at a wall-clock moment, and §10 asks for five-second accuracy,
which only the real clock can show.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import pytest

from scout.ipc import messages as m
from scout.scheduler import Reminders
from scout.store import Connection, apply_migrations, open_database
from scout.store.models import Task
from scout.store.repositories import Store

KEY = "d" * 64
SOON_MS = 60


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    return opened


class Shell:
    """What the core sent to the shell."""

    def __init__(self) -> None:
        self.frames: list[Any] = []

    async def send(self, frame: Any) -> None:
        self.frames.append(frame)

    @property
    def reminders(self) -> list[m.ReminderFiredPayload]:
        return [frame.payload for frame in self.frames if isinstance(frame, m.ReminderFired)]

    async def wait_for_one(self, *, seconds: float = 2.0) -> m.ReminderFiredPayload:
        for _ in range(int(seconds * 100)):
            if self.reminders:
                return self.reminders[0]
            await asyncio.sleep(0.01)
        raise AssertionError("no reminder fired")


def a_task(
    store: Store,
    *,
    remind_at: datetime | None,
    status: Literal["open", "done", "cancelled"] = "open",
    title: str = "submit the form",
) -> Task:
    row = Task(
        id=str(uuid4()),
        title=title,
        remind_at=remind_at,
        status=status,
        created_at=datetime.now(UTC),
    )
    return store.tasks.add(row)


@pytest.fixture
def shell() -> Shell:
    return Shell()


@pytest.fixture
async def reminders(connection: Connection, shell: Shell) -> Any:
    scheduler = Reminders(connection, send=shell.send)
    yield scheduler
    await scheduler.stop()


# --- Firing (§4.4) ----------------------------------------------------------


async def test_a_reminder_fires_at_its_time(
    connection: Connection, shell: Shell, reminders: Reminders
) -> None:
    store = Store(connection)
    when = datetime.now(UTC) + timedelta(milliseconds=SOON_MS)
    row = a_task(store, remind_at=when)

    await reminders.start()
    reminders.schedule(row)
    fired = await shell.wait_for_one()

    assert str(fired.task_id) == row.id
    assert fired.title == "submit the form"
    assert fired.late is False


async def test_it_fires_close_enough_to_the_time_it_was_given(
    connection: Connection, shell: Shell, reminders: Reminders
) -> None:
    """§10: within five seconds of `remind_at`."""
    store = Store(connection)
    when = datetime.now(UTC) + timedelta(milliseconds=SOON_MS)
    row = a_task(store, remind_at=when)

    await reminders.start()
    reminders.schedule(row)
    await shell.wait_for_one()

    assert abs((datetime.now(UTC) - when).total_seconds()) < 5


async def test_the_row_is_left_alone_when_it_fires(
    connection: Connection, shell: Shell, reminders: Reminders
) -> None:
    """§4.6: nothing is deleted, and firing is not completing."""
    store = Store(connection)
    row = a_task(store, remind_at=datetime.now(UTC) + timedelta(milliseconds=SOON_MS))

    await reminders.start()
    reminders.schedule(row)
    await shell.wait_for_one()

    after = store.tasks.get(row.id)
    assert after is not None
    assert after.status == "open"
    assert after.completed_at is None


async def test_a_task_with_no_time_schedules_nothing(
    connection: Connection, reminders: Reminders
) -> None:
    row = a_task(Store(connection), remind_at=None)

    await reminders.start()
    reminders.schedule(row)

    assert reminders.pending == []


# --- Surviving a restart (§4.5) ---------------------------------------------


async def test_every_open_reminder_is_read_back_on_start(
    connection: Connection, reminders: Reminders
) -> None:
    """The restart case: the rows were written by a core that is gone."""
    store = Store(connection)
    later = datetime.now(UTC) + timedelta(hours=2)
    first = a_task(store, remind_at=later, title="submit the form")
    second = a_task(store, remind_at=later + timedelta(hours=1), title="call the bank")
    a_task(store, remind_at=None, title="buy milk")

    await reminders.start()

    assert sorted(reminders.pending) == sorted([first.id, second.id])


async def test_a_reminder_slept_through_fires_once_and_says_it_is_late(
    connection: Connection, shell: Shell, reminders: Reminders
) -> None:
    """§4.5. The label is the whole point: at nine in the morning, "submit the
    form" with no "this was due last night" is a reminder the user reads as
    now."""
    row = a_task(Store(connection), remind_at=datetime.now(UTC) - timedelta(hours=3))

    await reminders.start()
    fired = await shell.wait_for_one()

    assert str(fired.task_id) == row.id
    assert fired.late is True
    assert len(shell.reminders) == 1, "once, not once per restart loop"
    assert reminders.pending == [], "a time in the past is not waiting for anything"


@pytest.mark.parametrize("status", ["done", "cancelled"])
async def test_a_closed_task_is_not_reminded_about(
    connection: Connection,
    shell: Shell,
    reminders: Reminders,
    status: Literal["done", "cancelled"],
) -> None:
    a_task(Store(connection), remind_at=datetime.now(UTC) - timedelta(hours=3), status=status)

    await reminders.start()
    await asyncio.sleep(0.05)

    assert shell.reminders == []
    assert reminders.pending == []


# --- Changing one's mind ----------------------------------------------------


async def test_cancelling_a_reminder_stops_it(
    connection: Connection, shell: Shell, reminders: Reminders
) -> None:
    row = a_task(Store(connection), remind_at=datetime.now(UTC) + timedelta(milliseconds=SOON_MS))

    await reminders.start()
    reminders.schedule(row)
    reminders.cancel(row.id)
    await asyncio.sleep(SOON_MS / 1000 + 0.1)

    assert shell.reminders == []
    assert reminders.pending == []


async def test_scheduling_the_same_task_twice_fires_once(
    connection: Connection, shell: Shell, reminders: Reminders
) -> None:
    """A task whose time was changed is one reminder, not two."""
    store = Store(connection)
    row = a_task(store, remind_at=datetime.now(UTC) + timedelta(hours=1))

    await reminders.start()
    reminders.schedule(row)
    moved = row.model_copy(
        update={"remind_at": datetime.now(UTC) + timedelta(milliseconds=SOON_MS)}
    )
    reminders.schedule(moved)
    await shell.wait_for_one()
    await asyncio.sleep(0.05)

    assert len(shell.reminders) == 1
    assert reminders.pending == []


async def test_stopping_leaves_nothing_running(connection: Connection, shell: Shell) -> None:
    scheduler = Reminders(connection, send=shell.send)
    row = a_task(Store(connection), remind_at=datetime.now(UTC) + timedelta(milliseconds=SOON_MS))
    await scheduler.start()
    scheduler.schedule(row)

    await scheduler.stop()
    await asyncio.sleep(SOON_MS / 1000 + 0.1)

    assert shell.reminders == [], "a stopped scheduler is stopped"
