"""What the shell is told when it connects (T2.56).

The core starts before the shell is there to listen, and a frame sent while
nothing is connected is dropped. So everything the shell has to know -- the open
tasks (F14 §5), the plugins and which of them need approving (F10 §4.3), and
the reminders that came due while nobody was listening (F14 §4.5) -- goes out in
answer to `hello`.

A real `IpcServer` and a real client throughout: a test that hands the session a
list to append to is always "connected", and passes whether or not the shell
would have heard a word of it.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from websockets.asyncio.client import ClientConnection, connect

from scout.bus import EventBus
from scout.config import Settings, with_setting
from scout.config.paths import AppPaths, app_paths
from scout.ipc.messages import (
    Hello,
    HelloPayload,
    Ping,
    PluginPermissionAnswered,
    PluginPermissionAnsweredPayload,
)
from scout.ipc.server import IpcServer
from scout.main import _Session
from scout.store import Connection, apply_migrations, open_database
from scout.store.models import Memory, Task
from scout.store.repositories import Store

pytestmark = pytest.mark.usefixtures("machine")

KEY = "a" * 64
TOKEN = "0" * 64

MANIFEST = """
id = "portal"
name = "College portal"
version = "1.0.0"
min_core_version = "0.1.0"
description = "Opens the college portal"
permissions = ["browser.open"]

[[tools]]
name = "open_portal"
description = "Open the college portal in the browser"
risk_tier = 1
phrases = ["open my college portal"]
"""

TOOLS = """
from scout.sdk import Result


async def open_portal(ctx):
    return Result.ok("Opened the portal.")
"""

Heard = list[dict[str, Any]]
Running = Callable[[], AbstractAsyncContextManager[_Session]]


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    return opened


@pytest.fixture
def paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AppPaths:
    """A profile of its own, so the developer's plugins are not in the list."""
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    found = app_paths()
    found.create()
    return found


@pytest.fixture
def running(connection: Connection, paths: AppPaths, monkeypatch: pytest.MonkeyPatch) -> Running:
    """The core as `main` starts it, up and with nobody connected yet."""
    monkeypatch.setattr("scout.models.missing", list)

    @asynccontextmanager
    async def start() -> AsyncIterator[_Session]:
        async with EventBus() as bus:
            session = _Session(bus)
            # The briefing is F16's, and has a voice; it is not what this asks.
            session.build(with_setting(Settings(), briefing="off"), connection)
            session.server = IpcServer(session.handle, token=TOKEN)
            await session.start()
            await session.server.start(announce=False)
            try:
                yield session
            finally:
                await session.close()
                await session.server.stop()

    return start


@asynccontextmanager
async def a_shell(session: _Session) -> AsyncIterator[ClientConnection]:
    """Connect and say hello, and be gone from the server's side afterwards."""
    assert session.server is not None
    async with connect(f"ws://127.0.0.1:{session.server.port}/ipc") as client:
        hello = Hello(payload=HelloPayload(token=TOKEN, client="desktop-shell", client_version="0"))
        await client.send(hello.model_dump_json())
        assert json.loads(await client.recv())["type"] == "hello.ok"
        yield client
    server = session.server
    await until(lambda: not server.connected)


async def until(condition: Callable[[], bool]) -> None:
    for _ in range(1000):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("it never happened")


async def everything_said(session: _Session, client: ClientConnection) -> Heard:
    """Every frame sent so far, and none still on its way.

    Frames are read and written in order, so the first pong means the `hello`
    has been handled, and once the work it started is done, whatever is not here
    before the second was never sent. That is how a test can say a frame did
    *not* arrive without sleeping on it.
    """
    heard = await _until_pong(client)
    await until(lambda: not session._turns)
    return heard + await _until_pong(client)


async def _until_pong(client: ClientConnection) -> Heard:
    heard: Heard = []
    async with asyncio.timeout(10):
        await client.send(Ping().model_dump_json())
        while (frame := json.loads(await client.recv()))["type"] != "pong":
            heard.append(frame)
    return heard


def of(heard: Heard, kind: str) -> list[dict[str, Any]]:
    return [frame["payload"] for frame in heard if frame["type"] == kind]


def a_task(connection: Connection, title: str, *, remind_at: datetime | None = None) -> Task:
    return Store(connection).tasks.add(
        Task(id=str(uuid4()), title=title, remind_at=remind_at, created_at=datetime.now(UTC))
    )


def a_portal(paths: AppPaths) -> None:
    folder = paths.plugins_dir / "portal"
    folder.mkdir(parents=True)
    (folder / "plugin.toml").write_text(MANIFEST, encoding="utf-8")
    (folder / "tools.py").write_text(TOOLS, encoding="utf-8")


def yesterday() -> datetime:
    return datetime.now(UTC) - timedelta(days=1)


async def test_a_shell_that_connects_is_told_what_is_already_there(
    connection: Connection, paths: AppPaths, running: Running
) -> None:
    """The whole of it: tasks, plugins, the question about one, the reminder."""
    open_task = a_task(connection, "email the professor")
    missed = a_task(connection, "call the bank", remind_at=yesterday())
    a_portal(paths)

    async with running() as session, a_shell(session) as client:
        heard = await everything_said(session, client)

    [tasks] = of(heard, "tasks.listed")
    assert {row["task_id"] for row in tasks["tasks"]} == {open_task.id, missed.id}

    [plugins] = of(heard, "plugins.listed")
    states = {row["plugin_id"]: row["state"] for row in plugins["plugins"]}
    assert states["portal"] == "pending"
    assert states["tasks"] == "loaded"

    [asked] = of(heard, "plugin.permission.requested")
    assert asked["plugin_id"] == "portal"
    assert asked["permissions"] == ["browser.open"]

    [fired] = of(heard, "reminder.fired")
    assert fired["task_id"] == missed.id
    assert fired["late"] is True


async def test_the_memories_are_sent_on_every_connection(
    connection: Connection, paths: AppPaths, running: Running
) -> None:
    """The panel shows everything Scout keeps (F15 §7), and before any of it
    changes is when the user is most likely to look (T2.58)."""
    Store(connection).memories.add(
        Memory(id=str(uuid4()), kind="fact", content="i live in pune", created_at=datetime.now(UTC))
    )

    async with running() as session:
        async with a_shell(session) as client:
            first = await everything_said(session, client)
        async with a_shell(session) as client:
            second = await everything_said(session, client)

    for heard in (first, second):
        [listed] = of(heard, "memories.listed")
        assert [row["content"] for row in listed["memories"]] == ["i live in pune"]


async def test_a_second_connection_gets_the_lists_and_not_the_reminder(
    connection: Connection, paths: AppPaths, running: Running
) -> None:
    """A shell that restarted knows nothing, so it is told the state again. The
    user is not in that position: they have already been reminded."""
    a_task(connection, "call the bank", remind_at=yesterday())
    a_portal(paths)

    async with running() as session:
        async with a_shell(session) as client:
            first = await everything_said(session, client)
        async with a_shell(session) as client:
            second = await everything_said(session, client)

    assert len(of(first, "reminder.fired")) == 1
    assert of(second, "reminder.fired") == []
    for kind in ("tasks.listed", "plugins.listed", "plugin.permission.requested"):
        assert len(of(second, kind)) == 1, kind


async def test_the_question_a_connection_asks_can_be_answered(
    connection: Connection, paths: AppPaths, running: Running
) -> None:
    """F10 AC2 from a cold start, with no rescan in between: the shell can only
    approve a plugin with the id of a request it was sent."""
    a_portal(paths)

    async with running() as session, a_shell(session) as client:
        [asked] = of(await everything_said(session, client), "plugin.permission.requested")
        answer = PluginPermissionAnswered(
            payload=PluginPermissionAnsweredPayload(
                request_id=UUID(asked["request_id"]), granted=True, permissions=asked["permissions"]
            )
        )
        await client.send(answer.model_dump_json())
        [plugins] = of(await everything_said(session, client), "plugins.listed")

    states = {row["plugin_id"]: row["state"] for row in plugins["plugins"]}
    assert states["portal"] == "loaded"


async def test_a_reminder_that_comes_due_with_nobody_connected_is_kept(
    connection: Connection, running: Running
) -> None:
    """Between two shells is as good as Scout being off: its moment passed and
    nobody was told, so it is said at the next connection, as late."""
    task = a_task(
        connection, "take the dal off", remind_at=datetime.now(UTC) + timedelta(milliseconds=300)
    )

    async with running() as session:
        reminders = session.reminders
        assert reminders is not None
        await until(lambda: not reminders.pending)
        async with a_shell(session) as client:
            first = await everything_said(session, client)
        async with a_shell(session) as client:
            second = await everything_said(session, client)

    [fired] = of(first, "reminder.fired")
    assert fired["task_id"] == task.id
    assert fired["late"] is True
    assert of(second, "reminder.fired") == []


async def test_a_reminder_the_shell_heard_on_time_is_not_said_again(
    connection: Connection, running: Running
) -> None:
    """The other side of keeping them: one that did arrive is finished with.

    Set once the shell is there. Set before, it was a race against the start of the
    whole core, which a busy machine lost.
    """
    async with running() as session:
        reminders = session.reminders
        assert reminders is not None
        async with a_shell(session) as client, asyncio.timeout(10):
            soon = datetime.now(UTC) + timedelta(milliseconds=300)
            reminders.schedule(a_task(connection, "take the dal off", remind_at=soon))
            while (frame := json.loads(await client.recv()))["type"] != "reminder.fired":
                pass
        async with a_shell(session) as client:
            second = await everything_said(session, client)

    assert frame["payload"]["late"] is False
    assert of(second, "reminder.fired") == []
