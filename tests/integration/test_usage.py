"""The dashboard's numbers, from a real command to the frame (F23, T3.16)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from scout.bus import EventBus
from scout.config import Settings
from scout.ipc import Frame
from scout.ipc import messages as m
from scout.main import _Session
from scout.store import Connection, apply_migrations, open_database

pytestmark = pytest.mark.usefixtures("machine")

KEY = "9" * 64


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    return opened


class Desk:
    def __init__(self, session: _Session, sent: list[Frame]) -> None:
        self.session = session
        self.sent = sent

    async def send(self, frame: Frame) -> None:
        await self.session.handle(frame)
        while self.session._turns:
            await asyncio.gather(*list(self.session._turns), return_exceptions=True)

    async def say(self, text: str) -> None:
        await self.send(m.CommandSubmit(payload=m.CommandSubmitPayload(text=text, session_id=None)))

    async def ask(self, **wanted: Any) -> Frame:
        await self.send(m.Query(payload=m.QueryPayload(resource="metrics", filter=wanted)))
        return self.sent[-1]


@pytest.fixture
async def desk(connection: Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    sent: list[Frame] = []

    async def keep(frame: Frame) -> bool:
        sent.append(frame)
        return True

    async with EventBus() as bus:
        session = _Session(bus)
        session.build(Settings(), connection)
        monkeypatch.setattr(session, "_deliver", keep)
        assert session.plugins is not None
        session.plugins.discover()
        yield Desk(session, sent)
        await session.close()


async def test_ac4_a_finished_command_tells_an_open_dashboard(desk: Desk) -> None:
    await desk.say("volume 30")
    await desk.say("nobody knows what this means")

    told = [frame.payload for frame in desk.sent if isinstance(frame, m.MetricsUpdated)]
    assert [(each.commands, each.ok) for each in told] == [(1, 1), (2, told[1].ok)]
    finished = [i for i, frame in enumerate(desk.sent) if isinstance(frame, m.CommandFinished)]
    counted = [i for i, frame in enumerate(desk.sent) if isinstance(frame, m.MetricsUpdated)]
    assert all(after > before for before, after in zip(finished, counted, strict=True))


async def test_the_dashboard_gets_days_medians_and_the_limit(desk: Desk) -> None:
    await desk.say("volume 30")

    answer = await desk.ask(days=7)

    assert isinstance(answer, m.QueryResult)
    kinds = [row["kind"] for row in answer.payload.rows]
    assert kinds.count("day") == 7
    assert kinds.count("budget") == 1
    assert answer.payload.rows[6]["commands"] == 1
    assert {row["route"] for row in answer.payload.rows if row["kind"] == "route"} == {"rule"}


async def test_what_the_dashboard_cannot_ask_for_is_refused(desk: Desk) -> None:
    answer = await desk.ask(days=4000)
    assert isinstance(answer, m.Error)
    assert answer.payload.code == "bad_query"


async def test_silence_and_the_briefing_count_as_nothing(desk: Desk) -> None:
    """§4.3: only a command that was recorded is one."""
    await desk.session._brief()
    assert not any(isinstance(frame, m.MetricsUpdated) for frame in desk.sent)
