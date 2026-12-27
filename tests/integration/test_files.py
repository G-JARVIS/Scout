"""Files, from a request to the row in the log (F19).

The real session, Guard, plugin and capability over a temporary folder. The
program that opens a file and the Recycle Bin are the only stand-ins.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from structlog.testing import capture_logs

from scout.bus import EventBus
from scout.capabilities.files import GrantedFolders, WindowsFileChanges, WindowsFiles
from scout.config import Settings
from scout.ipc import Frame
from scout.ipc import messages as m
from scout.main import _Session
from scout.store import Connection, apply_migrations, open_database
from scout.store.records import verify_chain

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"
KEY = "f" * 64


class Desk:
    """The session, its files, and what the user would see."""

    def __init__(self, root: Path) -> None:
        self.documents = root / "Documents"
        self.downloads = root / "Downloads"
        self.elsewhere = root / "Elsewhere"
        for folder in (self.documents, self.downloads, self.elsewhere):
            folder.mkdir()
        self.opened: list[Path] = []
        self.recycled: list[Path] = []
        self.sent: list[Frame] = []
        self.folders = GrantedFolders((str(self.documents), str(self.downloads)), private=())
        self.session: _Session

    def recycle(self, path: Path) -> None:
        self.recycled.append(path)
        path.unlink()

    def put(self, folder: Path, name: str) -> Path:
        path = folder / name
        path.write_text(name, encoding="utf-8")
        return path

    async def settle(self) -> None:
        while self.session._turns:
            await asyncio.gather(*list(self.session._turns), return_exceptions=True)

    async def say(self, text: str) -> str:
        await self.session.handle(
            m.CommandSubmit(payload=m.CommandSubmitPayload(text=text, session_id=None))
        )
        await self.settle()
        return self.last(m.ReplyText).payload.text

    def ask(self, tool: str, **arguments: str) -> None:
        """The call a panel or the model would make, on its way."""
        pipeline = self.session.pipeline
        assert pipeline is not None
        self.session._start(pipeline.panel_action("files", tool, arguments, said="test"))

    async def question(self, *, after: int = 0) -> m.ConfirmationRequested:
        for _ in range(300):
            asked = self.of(m.ConfirmationRequested)
            if len(asked) > after:
                return asked[-1]
            await asyncio.sleep(0.01)
        raise AssertionError("Scout never asked")

    async def answer(self, question: m.ConfirmationRequested, *, granted: bool, kind: Any) -> None:
        await self.session.handle(
            m.ConfirmationAnswered(
                payload=m.ConfirmationAnsweredPayload(
                    confirmation_id=question.payload.confirmation_id,
                    granted=granted,
                    kind=kind,
                    typed_text=None,
                )
            )
        )
        if kind == "click":
            await self.settle()

    def of[FrameT: Frame](self, kind: type[FrameT]) -> list[FrameT]:
        return [frame for frame in self.sent if isinstance(frame, kind)]

    def last[FrameT: Frame](self, kind: type[FrameT]) -> FrameT:
        return self.of(kind)[-1]


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    return opened


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path.resolve()


@pytest.fixture
async def desk(
    home: Path, connection: Connection, machine: Any, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Desk]:
    made = Desk(home)
    machine.capabilities = replace(
        machine.capabilities,
        files=WindowsFiles(made.folders, opener=made.opened.append),
        file_changes=WindowsFileChanges(made.folders, recycler=made.recycle),
    )

    async def collect(frame: Frame) -> None:
        made.sent.append(frame)

    async with EventBus() as bus:
        session = _Session(bus)
        session.build(Settings(), connection)
        assert session.host is not None
        assert session.pipeline is not None
        session.host.load_all(PLUGINS)
        session._rules_changed()
        monkeypatch.setattr(session, "_send", collect)
        monkeypatch.setattr(session.pipeline, "_send", collect)
        made.session = session
        yield made
        await session.close()


def rows(connection: Connection) -> list[tuple[Any, ...]]:
    return [
        tuple(row)
        for row in connection.execute(
            "SELECT tool, status, confirmation, args_json, undoes FROM actions ORDER BY rowid"
        )
    ]


async def test_ac1_a_file_is_found_and_said_with_its_folder(desk: Desk) -> None:
    path = desk.put(desk.downloads, "DBMS assignment.pdf")

    reply = await desk.say("find my dbms assignment")

    assert "DBMS assignment.pdf in Downloads" in reply
    assert str(path) not in reply, "an address is not something to read aloud"


async def test_ac3_one_match_opens_and_several_are_asked_about(desk: Desk) -> None:
    path = desk.put(desk.downloads, "resume.pdf")

    await desk.say("resume wali pdf kholo")
    assert desk.opened == [path]

    desk.put(desk.documents, "resume old.pdf")
    reply = await desk.say("resume wali pdf kholo")
    assert desk.opened == [path], "nothing is guessed"
    assert "resume.pdf in Downloads" in reply
    assert "resume old.pdf in Documents" in reply
    assert reply.endswith("Which one?")


async def test_ac4_a_program_is_not_opened_and_scout_says_why(desk: Desk) -> None:
    desk.put(desk.downloads, "setup.exe")

    assert "program" in await desk.say("setup wali file kholo")
    assert desk.opened == []


async def test_ac5_nothing_moves_until_the_user_agrees_to_both_addresses(
    desk: Desk, connection: Connection
) -> None:
    path = desk.put(desk.downloads, "invoice.pdf")

    desk.ask("move_file", path=str(path), folder=str(desk.documents))
    question = await desk.question()

    assert str(path) in question.payload.summary
    assert str(desk.documents) in question.payload.summary
    assert question.payload.risk_tier == 2
    assert path.exists()
    await desk.answer(question, granted=False, kind="click")
    assert path.exists()
    assert rows(connection)[-1][:3] == ("move_file", "refused", "denied")


async def test_ac6_a_name_that_is_taken_is_said_instead_of_asked(
    desk: Desk, connection: Connection
) -> None:
    path = desk.put(desk.downloads, "a.pdf")
    desk.put(desk.downloads, "b.pdf")

    desk.ask("rename_file", path=str(path), new_name="b.pdf")
    await desk.settle()

    assert desk.of(m.ConfirmationRequested) == []
    assert "already" in desk.last(m.ReplyText).payload.text
    assert path.read_text() == "a.pdf"
    assert rows(connection)[-1][:3] == ("rename_file", "refused", "denied")


@pytest.mark.parametrize("tool", ["move_file", "rename_file"])
async def test_ac7_an_undo_puts_the_file_back(
    desk: Desk, connection: Connection, tool: str
) -> None:
    path = desk.put(desk.downloads, "invoice.pdf")
    where = {"move_file": {"folder": str(desk.documents)}, "rename_file": {"new_name": "bill.pdf"}}
    desk.ask(tool, path=str(path), **where[tool])
    await desk.answer(await desk.question(), granted=True, kind="click")
    assert not path.exists()
    [(action_id,)] = connection.execute("SELECT id FROM actions").fetchall()

    await desk.session.handle(
        m.ActionUndo(payload=m.ActionUndoPayload(action_id=UUID(str(action_id))))
    )
    question = await desk.question(after=1)
    assert not path.exists(), "an undo is a move, and a move asks"
    await desk.answer(question, granted=True, kind="click")

    assert path.read_text() == "invoice.pdf"
    assert rows(connection)[-1][-1] == action_id
    assert verify_chain(connection) == []


async def test_ac7_an_undo_fails_cleanly_when_the_file_has_moved_since(
    desk: Desk, connection: Connection
) -> None:
    path = desk.put(desk.downloads, "invoice.pdf")
    desk.ask("move_file", path=str(path), folder=str(desk.documents))
    await desk.answer(await desk.question(), granted=True, kind="click")
    (desk.documents / "invoice.pdf").rename(desk.elsewhere / "invoice.pdf")
    [(action_id,)] = connection.execute("SELECT id FROM actions").fetchall()

    await desk.session.handle(
        m.ActionUndo(payload=m.ActionUndoPayload(action_id=UUID(str(action_id))))
    )
    await desk.settle()

    assert len(desk.of(m.ConfirmationRequested)) == 1
    assert (desk.elsewhere / "invoice.pdf").exists()


async def test_ac9_a_click_recycles_and_a_voice_does_not(desk: Desk) -> None:
    path = desk.put(desk.downloads, "old resume.pdf")
    desk.ask("delete_file", path=str(path))
    question = await desk.question()
    assert (question.payload.risk_tier, "voice" in question.payload.accepts) == (3, False)
    assert str(path) in question.payload.summary

    await desk.answer(question, granted=True, kind="voice")
    await asyncio.sleep(0.05)
    assert path.exists()
    assert desk.recycled == []

    await desk.answer(question, granted=True, kind="click")
    assert desk.recycled == [path]


async def test_ac10_no_file_name_is_logged_above_debug(desk: Desk) -> None:
    path = desk.put(desk.downloads, "medical report.pdf")

    with capture_logs() as logged:
        await desk.say("find my medical report")
        await desk.say("medical report wali pdf kholo")
        desk.ask("move_file", path=str(path), folder=str(desk.documents))
        await desk.answer(await desk.question(), granted=True, kind="click")
        desk.ask("delete_file", path=str(path))
        await desk.settle()

    said = [line for line in logged if line["log_level"] != "debug"]
    assert {"files.searched", "files.opened", "files.moved"} <= {line["event"] for line in said}
    assert "medical" not in repr(said).casefold()


async def test_the_folders_in_settings_are_the_folders_scout_uses(
    desk: Desk, machine: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk.session._config_file = tmp_path / "config.toml"

    async def choose(value: object) -> None:
        await desk.session.handle(
            m.SettingsSet(payload=m.SettingsSetPayload(key="file_folders", value=value))
        )
        await desk.settle()

    await choose([str(desk.elsewhere)])
    assert machine.folders.roots() == (desk.elsewhere,)

    await choose(["Documents"])
    assert "not a valid setting" in desk.last(m.Error).payload.message
    assert machine.folders.roots() == (desk.elsewhere,)
