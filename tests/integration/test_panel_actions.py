"""A click in a panel is in the audit chain (T2.43).

`02-architecture.md` §3: the shell asks, the core acts, and every action goes
through the Guard. The task panel's tick and cross did go through the Guard --
they call the `tasks` tool like anything else -- but they went through it
*outside a turn*, and the pipeline sets the action observer only for the length
of one. So a click wrote no `commands` row, and with no command row there was
nothing for an `actions` row to belong to: `actions.command_id` is a foreign
key. The one kind of action a user takes deliberately, with their own hand, was
the one kind that left no trace.

What this file asserts is the chain: a click leaves a `commands` row whose
route says it was a click, an `actions` row that belongs to it, and a hash
chain that verifies like any other turn's.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

import pytest

from scout.bus import EventBus
from scout.config import Settings
from scout.ipc import Frame
from scout.ipc.messages import (
    ModeActivate,
    ModeActivatePayload,
    TasksUpdated,
    TasksUpdatedPayload,
)
from scout.main import _Session
from scout.store import Connection, Store, apply_migrations, open_database
from scout.store.models import Task
from scout.store.records import verify_chain

PLUGINS = Path(__file__).resolve().parent.parent.parent / "plugins"

KEY = "7" * 64


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    return opened


@pytest.fixture
async def session(
    connection: Connection,
    monkeypatch: pytest.MonkeyPatch,
    machine: object,
) -> Any:
    sent: list[Frame] = []

    async def collect(frame: Frame) -> None:
        sent.append(frame)

    async with EventBus() as bus:
        built = _Session(bus)
        built.build(Settings(), connection)
        # The shipped plugins, approved: `start()` would discover them and
        # leave them pending, and a pending plugin's tool is refused -- which
        # is F10's rule and not what this file is about.
        assert built.host is not None
        built.host.load_all(PLUGINS)
        monkeypatch.setattr(built, "_send", collect)
        built.sent = sent  # type: ignore[attr-defined]
        yield built
        await built.close()


async def settle(session: Any) -> None:
    for _ in range(200):
        if not session._turns:
            return
        await asyncio.gather(*list(session._turns), return_exceptions=True)
    raise AssertionError("the click never finished")


def a_task(connection: Connection, title: str) -> str:
    task = Task(id=str(uuid4()), title=title, remind_at=None, created_at=datetime.now(UTC))
    Store(connection).tasks.add(task)
    return task.id


def commands(connection: Connection) -> list[tuple[Any, ...]]:
    return [
        tuple(row)
        for row in connection.execute(
            "SELECT id, transcript, route, intent, status FROM commands ORDER BY created_at"
        ).fetchall()
    ]


def actions(connection: Connection) -> list[tuple[Any, ...]]:
    return [
        tuple(row)
        for row in connection.execute(
            "SELECT command_id, plugin_id, tool, risk_tier, confirmation, status "
            "FROM actions ORDER BY seq"
        ).fetchall()
    ]


# --- The tick and the cross -------------------------------------------------


async def test_marking_a_task_done_writes_a_command_row(
    session: Any, connection: Connection
) -> None:
    task_id = a_task(connection, "submit the fee receipt")

    await session.handle(
        TasksUpdated(payload=TasksUpdatedPayload(task_id=UUID(task_id), status="done"))
    )
    await settle(session)

    rows = commands(connection)
    assert len(rows) == 1
    assert rows[0][2] == "panel", "a click is not a spoken rule command"
    assert rows[0][3] == "tasks.complete_task"
    assert rows[0][4] == "ok"


async def test_the_action_belongs_to_that_command(session: Any, connection: Connection) -> None:
    """The point of the row: `actions.command_id` is a foreign key, so without
    it the tool call has nothing to hang from."""
    task_id = a_task(connection, "email the professor")

    await session.handle(
        TasksUpdated(payload=TasksUpdatedPayload(task_id=UUID(task_id), status="done"))
    )
    await settle(session)

    command = commands(connection)[0]
    ran = actions(connection)
    assert len(ran) == 1
    assert ran[0][0] == command[0]
    assert ran[0][1:3] == ("tasks", "complete_task")
    assert ran[0][4] == "none", "a T1 task edit needs no confirmation"
    assert ran[0][5] == "ok"


async def test_the_chain_still_verifies_after_a_click(session: Any, connection: Connection) -> None:
    """A row that is in the log but not in the chain is worse than no row."""
    first = a_task(connection, "one")
    second = a_task(connection, "two")

    pairs: tuple[tuple[str, Literal["done", "cancelled"]], ...] = (
        (first, "done"),
        (second, "cancelled"),
    )
    for task_id, status in pairs:
        await session.handle(
            TasksUpdated(payload=TasksUpdatedPayload(task_id=UUID(task_id), status=status))
        )
        await settle(session)

    assert len(actions(connection)) == 2
    assert verify_chain(connection) == []


async def test_cancelling_records_the_tool_it_actually_called(
    session: Any, connection: Connection
) -> None:
    task_id = a_task(connection, "the bank thing")

    await session.handle(
        TasksUpdated(payload=TasksUpdatedPayload(task_id=UUID(task_id), status="cancelled"))
    )
    await settle(session)

    assert actions(connection)[0][2] == "cancel_task"
    assert commands(connection)[0][3] == "tasks.cancel_task"


async def test_the_transcript_says_what_the_click_was(session: Any, connection: Connection) -> None:
    """There is no transcript for a click, and the column is NOT NULL. It holds
    what the user did, in words, so the history reads as a history."""
    task_id = a_task(connection, "submit the fee receipt")

    await session.handle(
        TasksUpdated(payload=TasksUpdatedPayload(task_id=UUID(task_id), status="done"))
    )
    await settle(session)

    transcript = commands(connection)[0][1]
    assert "panel" in transcript.lower()
    assert "complete_task" in transcript


# --- The mode buttons, which took the same path ------------------------------


async def test_activating_a_mode_from_the_shell_is_a_click_too(
    session: Any, connection: Connection, machine: Any
) -> None:
    """`mode.activate` already ran as a turn (T2.3), but recorded itself as a
    rule command -- indistinguishable afterwards from the user saying "study
    mode" out loud. It is a click, and now says so."""
    await session.handle(ModeActivate(payload=ModeActivatePayload(mode="study")))
    await settle(session)

    rows = commands(connection)
    assert rows, "activating a mode records a command"
    assert rows[0][2] == "panel"
    assert rows[0][3] == "modes.start_mode"
    # The shipped mode, on a stand-in for the computer.
    assert [kind for kind, _ in machine.did] == ["launch", "open", "volume"]
    assert machine.did[0] == ("launch", "notepad")
    assert machine.did[2] == ("volume", 30)


async def test_a_task_that_does_not_exist_still_leaves_a_row(
    session: Any, connection: Connection
) -> None:
    """A click on a stale panel is a thing that happened, and the log is for
    what happened rather than for what succeeded."""
    await session.handle(TasksUpdated(payload=TasksUpdatedPayload(task_id=uuid4(), status="done")))
    await settle(session)

    rows = commands(connection)
    assert len(rows) == 1
    assert rows[0][4] == "failed"
    assert actions(connection)[0][5] == "failed"
