"""The action log over the socket: live rows, the list, undo and verify (T3.2, T3.3).

`F17-action-log-and-undo.md` §8, driven through the frames the shell sends and
against the plugins that ship, with the computer replaced.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

from scout.bus import EventBus
from scout.config import Settings
from scout.ipc import Frame
from scout.ipc import messages as m
from scout.main import _Session
from scout.store import Connection, apply_migrations, open_database
from scout.store.records import verify_chain

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"
KEY = "7" * 64


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    return opened


class Shell:
    """The far end of the socket: what it asked for, and what came back."""

    def __init__(self, session: _Session, sent: list[Frame]) -> None:
        self.session = session
        self.sent = sent

    async def send(self, frame: Frame) -> None:
        await self.session.handle(frame)
        for _ in range(200):
            if not self.session._turns:
                return
            await asyncio.gather(*list(self.session._turns), return_exceptions=True)
        raise AssertionError("the turn never finished")

    async def say(self, text: str) -> None:
        await self.send(m.CommandSubmit(payload=m.CommandSubmitPayload(text=text, session_id=None)))

    async def log(self, **filters: Any) -> list[dict[str, Any]]:
        await self.send(m.Query(payload=m.QueryPayload(resource="actions", filter=filters)))
        return self.last(m.QueryResult).payload.rows

    async def undo(self, action_id: str) -> None:
        await self.send(m.ActionUndo(payload=m.ActionUndoPayload(action_id=UUID(action_id))))

    def of[FrameT: Frame](self, kind: type[FrameT]) -> list[FrameT]:
        return [frame for frame in self.sent if isinstance(frame, kind)]

    def last[FrameT: Frame](self, kind: type[FrameT]) -> FrameT:
        found = self.of(kind)
        assert found, f"no {kind.__name__} was sent"
        return found[-1]


@pytest.fixture
async def shell(
    connection: Connection, monkeypatch: pytest.MonkeyPatch, machine: Any
) -> AsyncIterator[Shell]:
    sent: list[Frame] = []

    async def collect(frame: Frame) -> None:
        sent.append(frame)

    async with EventBus() as bus:
        session = _Session(bus)
        session.build(Settings(), connection)
        assert session.host is not None
        session.host.load_all(PLUGINS)
        session._rules_changed()
        monkeypatch.setattr(session, "_send", collect)
        assert session.pipeline is not None
        monkeypatch.setattr(session.pipeline, "_send", collect)
        yield Shell(session, sent)
        await session.close()


# AC4: the live rows


async def test_ac4_a_tool_is_announced_before_it_runs_and_settled_after(
    shell: Shell, machine: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    announced_first: list[bool] = []

    async def set_volume(percent: int) -> None:
        announced_first.append(bool(shell.of(m.ActionStarted)) and not shell.of(m.ActionFinished))

    monkeypatch.setattr(machine.capabilities.audio, "set_volume", set_volume)

    await shell.say("set the volume to 30")

    started, finished = shell.last(m.ActionStarted), shell.last(m.ActionFinished)
    assert announced_first == [True]
    assert (started.payload.plugin_id, started.payload.tool) == ("system", "set_volume")
    assert started.payload.args == {"percent": 30}
    assert finished.payload.action_id == started.payload.action_id
    assert (finished.payload.status, finished.payload.undoable) == ("ok", True)
    # The live row and the stored one are the same row.
    assert (await shell.log())[0]["action_id"] == str(started.payload.action_id)


async def test_ac4_a_tool_that_was_stopped_settles_too(
    shell: Shell, machine: Any, monkeypatch: pytest.MonkeyPatch, connection: Connection
) -> None:
    """ADR 0013: it may have done its work, so it leaves a row."""
    running = asyncio.Event()

    async def never(percent: int) -> None:
        running.set()
        await asyncio.sleep(60)

    monkeypatch.setattr(machine.capabilities.audio, "set_volume", never)

    await shell.session.handle(
        m.CommandSubmit(
            payload=m.CommandSubmitPayload(text="set the volume to 30", session_id=None)
        )
    )
    await asyncio.wait_for(running.wait(), 5)
    await shell.send(m.Cancel(payload=m.CancelPayload(session_id=None, source="escape")))

    finished = shell.last(m.ActionFinished).payload
    assert (finished.status, finished.error, finished.undoable) == ("failed", "stopped", False)
    assert (await shell.log())[0]["error"] == "stopped"
    assert verify_chain(connection) == []


async def test_ac4_a_call_that_was_refused_arrives_like_any_other_row(shell: Shell) -> None:
    """Nobody answers `yes`, so the shutdown is a denial."""
    assert shell.session.pipeline is not None

    await shell.session.handle(
        m.CommandSubmit(
            payload=m.CommandSubmitPayload(text="shut down the computer", session_id=None)
        )
    )
    question = await _question(shell)
    assert not shell.of(m.ActionStarted), "nothing has started while the question is open"
    await shell.send(_answer(question, granted=False))

    started, finished = shell.last(m.ActionStarted).payload, shell.last(m.ActionFinished).payload
    assert started.action_id == finished.action_id
    assert (started.tool, finished.status, finished.confirmation) == (
        "shutdown",
        "refused",
        "denied",
    )


# AC1, AC2, AC3: the list


async def test_the_answer_names_the_question_and_carries_no_undo_data(shell: Shell) -> None:
    await shell.say("set the volume to 30")
    query = m.Query(payload=m.QueryPayload(resource="actions"))

    await shell.send(query)

    answer = shell.last(m.QueryResult)
    assert answer.corr_id == query.id
    assert answer.payload.rows[0]["args"] == {"percent": 30}
    assert "undo" not in answer.payload.rows[0]
    assert not any("undo_json" in frame.model_dump_json() for frame in shell.sent)


@pytest.mark.parametrize(
    "filters",
    [
        {"status": "exploded"},
        {"day": "yesterday"},
        {"transcript": "anything"},
        {"day": "2026-13-45"},
    ],
)
async def test_a_filter_the_core_does_not_know_is_an_error(
    shell: Shell, filters: dict[str, Any]
) -> None:
    query = m.Query(payload=m.QueryPayload(resource="actions", filter=filters))

    await shell.send(query)

    assert not shell.of(m.QueryResult)
    assert shell.last(m.Error).corr_id == query.id


# AC5, AC6, AC7: undo


async def test_ac5_undo_puts_the_volume_back_and_writes_a_row_of_its_own(
    shell: Shell, machine: Any, connection: Connection
) -> None:
    await shell.say("set the volume to 30")
    action_id = (await shell.log())[0]["action_id"]
    before = _stored(connection, action_id)

    await shell.undo(action_id)

    assert machine.did == [("volume", 30), ("volume", 50)]
    undoing, first = await shell.log()
    assert undoing["undoes"] == action_id
    assert (first["action_id"], first["status"], first["undoable"]) == (action_id, "undone", False)
    assert _stored(connection, action_id) == before, "history is never edited"
    assert verify_chain(connection) == []
    route = connection.execute("SELECT route FROM commands ORDER BY rowid DESC").fetchone()[0]
    assert route == "panel"


async def test_ac5_the_shell_is_told_the_first_action_is_undone(shell: Shell) -> None:
    await shell.say("set the volume to 30")
    action_id = (await shell.log())[0]["action_id"]

    await shell.undo(action_id)

    settled = [
        (str(frame.payload.action_id) == action_id, frame.payload.status)
        for frame in shell.of(m.ActionFinished)
    ]
    assert settled == [(True, "ok"), (False, "ok"), (True, "undone")]


async def test_ac6_an_undo_asked_for_twice_happens_once(shell: Shell, machine: Any) -> None:
    await shell.say("set the volume to 30")
    action_id = (await shell.log())[0]["action_id"]
    await shell.undo(action_id)

    await shell.undo(action_id)

    assert machine.did == [("volume", 30), ("volume", 50)]
    assert shell.last(m.Error).payload.code == "not_undoable"


async def test_an_undo_for_a_plugin_that_is_gone_changes_nothing(
    shell: Shell, machine: Any
) -> None:
    """§4.8."""
    await shell.say("set the volume to 30")
    action_id = (await shell.log())[0]["action_id"]
    assert shell.session.host is not None
    shell.session.host.unload("system")

    await shell.undo(action_id)

    assert machine.did == [("volume", 30)]
    assert shell.last(m.Error).payload.code == "not_undoable"
    assert len(await shell.log()) == 1


async def test_an_action_nobody_recorded_is_an_error(shell: Shell) -> None:
    await shell.undo(str(uuid4()))

    assert shell.last(m.Error).payload.code == "not_undoable"


async def test_undo_data_an_old_plugin_wrote_is_checked_like_any_argument(
    shell: Shell, machine: Any, connection: Connection
) -> None:
    """§6: the row may be older than the tool."""
    await shell.say("set the volume to 30")
    action_id = (await shell.log())[0]["action_id"]
    connection.execute('UPDATE actions SET undo_json = \'{"percent": "loud"}\'')

    await shell.undo(action_id)

    assert machine.did == [("volume", 30)]
    undoing, first = await shell.log()
    assert (undoing["status"], first["status"]) == ("refused", "ok")


TOUCHY = {
    "plugin.toml": """
id = "touchy"
name = "Touchy"
version = "1.0.0"
min_core_version = "0.1.0"
description = "Moves something, after asking"
permissions = []

[[tools]]
name = "put"
description = "Put it somewhere"
risk_tier = 2
undoable = true

[tools.params]
place = { type = "string", maxLength = 40 }
""",
    "tools.py": '''
from scout.sdk import Result

PLACES = ["here"]


async def put(ctx, place):
    """Put it somewhere."""
    before = PLACES[-1]
    PLACES.append(place)
    return Result.reversible(f"Put {place}", undo={"place": before})
''',
}


async def test_ac7_undoing_a_t2_action_asks_first(shell: Shell, tmp_path: Path) -> None:
    folder = tmp_path / "touchy"
    folder.mkdir()
    for name, text in TOUCHY.items():
        (folder / name).write_text(text, encoding="utf-8")
    assert shell.session.host is not None
    loaded = shell.session.host.load(folder)
    places = loaded.functions["put"].__globals__["PLACES"]
    assert shell.session.pipeline is not None
    shell.session._start(
        shell.session.pipeline.panel_action("touchy", "put", {"place": "away"}, said="test")
    )
    await shell.send(_answer(await _question(shell), granted=True))
    action_id = (await shell.log())[0]["action_id"]
    asked = len(shell.of(m.ConfirmationRequested))

    await shell.session.handle(m.ActionUndo(payload=m.ActionUndoPayload(action_id=UUID(action_id))))
    question = await _question(shell, after=asked)

    assert places == ["here", "away"], "nothing moves until the user answers"
    await shell.send(_answer(question, granted=True))
    assert places == ["here", "away", "here"]


# AC8: the Verify button


async def test_ac8_verify_says_the_log_adds_up(shell: Shell) -> None:
    await shell.say("set the volume to 30")
    asked = m.ActionsVerify()

    await shell.send(asked)

    answer = shell.last(m.ActionsVerified)
    assert answer.corr_id == asked.id
    assert (answer.payload.checked, answer.payload.ok, answer.payload.problems) == (1, True, ())


async def test_ac8_verify_names_the_first_altered_row(shell: Shell, connection: Connection) -> None:
    await shell.say("set the volume to 30")
    action_id = (await shell.log())[0]["action_id"]
    connection.execute("UPDATE actions SET confirmation = 'click'")

    await shell.send(m.ActionsVerify())

    payload = shell.last(m.ActionsVerified).payload
    assert not payload.ok
    assert str(payload.problems[0].action_id) == action_id
    # §4.9: Scout goes on working, and goes on recording.
    await shell.say("set the volume to 40")
    assert len(await shell.log()) == 2


def _stored(connection: Connection, action_id: str) -> tuple[Any, ...]:
    return tuple(connection.execute("SELECT * FROM actions WHERE id = ?", (action_id,)).fetchone())


async def _question(shell: Shell, *, after: int = 0) -> m.ConfirmationRequested:
    for _ in range(500):
        asked = shell.of(m.ConfirmationRequested)
        if len(asked) > after:
            return asked[-1]
        await asyncio.sleep(0.01)
    raise AssertionError("Scout never asked")


def _answer(question: m.ConfirmationRequested, *, granted: bool) -> m.ConfirmationAnswered:
    return m.ConfirmationAnswered(
        payload=m.ConfirmationAnsweredPayload(
            confirmation_id=question.payload.confirmation_id,
            granted=granted,
            kind="click",
            typed_text=None,
        )
    )
