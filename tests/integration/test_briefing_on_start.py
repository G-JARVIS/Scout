"""The briefing a real start sends (F16 §9, T2.21).

The unit tests cover the lines. This covers the part that only exists once the
pieces are together: it is sent when the shell connects, it is spoken through
the speaker the core built, it happens once per run, and the settings decide
whether any of it happens at all.

The core's own `_Session` is what answers here, not a stand-in, because the
whole question is what a real start does.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from websockets.asyncio.client import connect

from scout.bus import EventBus
from scout.config import Settings, with_setting
from scout.ipc import Frame
from scout.ipc.messages import BriefingDismissed, BriefingReady, Hello, HelloPayload
from scout.ipc.server import IpcServer
from scout.main import _Session
from scout.store import Connection, apply_migrations, open_database
from scout.store.models import Task
from scout.store.repositories import Store

pytestmark = pytest.mark.usefixtures("machine")
"""Every session here is the core's own; the computer it acts on is not."""

KEY = "f" * 64


def _hello() -> Hello:
    """What the shell sends on connecting. The token is checked by the server,
    not by the session, so any valid-shaped one does here."""
    return Hello(
        payload=HelloPayload(token="0" * 64, client="desktop-shell", client_version="test")
    )


class FakeSpeaker:
    """A speaker that records instead of playing."""

    def __init__(self) -> None:
        self.said: list[str] = []
        self.interrupted = 0
        self.muted = False

    async def say(self, text: str) -> object:
        self.said.append(text)
        return None

    def interrupt(self) -> None:
        self.interrupted += 1

    def set_muted(self, muted: bool) -> None:
        self.muted = muted


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    return opened


def a_task(title: str, *, remind_at: datetime | None = None) -> Task:
    return Task(id=str(uuid4()), title=title, remind_at=remind_at, created_at=datetime.now(UTC))


def midday() -> datetime:
    """Noon today, in the zone the briefing reads (§4.3).

    Not "two hours from now", which is what this said first: a briefing lists
    *today's* reminders in the user's own zone, so a test run at ten at night
    put the reminder on tomorrow and found one line short. Noon is today at
    every hour of the day.
    """
    zone = ZoneInfo(Settings().timezone)
    local = datetime.now(zone).replace(hour=12, minute=0, second=0, microsecond=0)
    return local.astimezone(UTC)


async def _settle(session: _Session) -> None:
    """Wait for the turn the session started off the frame reader."""
    for _ in range(50):
        if not session._turns:
            return
        await asyncio.gather(*list(session._turns), return_exceptions=True)
    raise AssertionError("the briefing never finished")


async def test_the_shell_connecting_gets_the_briefing(
    connection: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC1, over the real session: tasks in, lines out, spoken."""
    store = Store(connection)
    store.tasks.add(a_task("submit the fee receipt", remind_at=midday()))
    store.tasks.add(a_task("email the professor"))

    _, sent, speaker = await _collect(connection, Settings(), monkeypatch)

    briefings = [frame for frame in sent if isinstance(frame, BriefingReady)]
    assert len(briefings) == 1
    kinds = [line.kind for line in briefings[0].payload.lines]
    assert kinds == ["greeting", "tasks", "reminders"]
    assert briefings[0].payload.spoken is True
    assert len(speaker.said) == 1
    assert "submit the fee receipt" in speaker.said[0]


async def test_a_shell_that_only_connects_is_told_both_things(
    connection: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same, over the socket the shell really uses.

    Every other test here hands the session its `hello` directly, so none of
    them could tell that the server kept it. This one connects, says nothing
    else, and waits for what a first start depends on: the briefing, and what
    setup still needs.
    """
    monkeypatch.setattr("scout.models.missing", list)
    async with EventBus() as bus:
        session = _Session(bus)
        session.build(Settings(), connection)
        monkeypatch.setattr(session, "speaker", FakeSpeaker())
        session.server = IpcServer(session.handle, token="0" * 64)
        await session.server.start(announce=False)
        told: set[str] = set()
        try:
            async with (
                asyncio.timeout(10),
                connect(f"ws://127.0.0.1:{session.server.port}/ipc") as client,
            ):
                await client.send(_hello().model_dump_json())
                while not {"briefing.ready", "setup.status"} <= told:
                    told.add(json.loads(await client.recv())["type"])
        except TimeoutError:
            pytest.fail(f"the shell connected and heard only {sorted(told)}")
        finally:
            await session.close()
            await session.server.stop()


async def test_a_second_connection_does_not_repeat_it(
    connection: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC3: a shell restart is not a second morning."""
    Store(connection).tasks.add(a_task("email the professor"))

    async with EventBus() as bus:
        session = _Session(bus)
        session.build(Settings(), connection)
        speaker = FakeSpeaker()
        monkeypatch.setattr(session, "speaker", speaker)
        sent: list[Frame] = []

        async def collect(frame: Frame) -> None:
            sent.append(frame)

        monkeypatch.setattr(session, "_send", collect)
        await session.handle(_hello())
        await _settle(session)
        await session.handle(_hello())
        await _settle(session)
        await session.close()

    assert len([frame for frame in sent if isinstance(frame, BriefingReady)]) == 1
    assert len(speaker.said) == 1


async def test_silent_shows_it_and_says_nothing(
    connection: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC4, the setting rather than the mute: the lines still arrive."""
    Store(connection).tasks.add(a_task("email the professor"))

    settings = with_setting(Settings(), briefing="silent")
    _, sent, speaker = await _collect(connection, settings, monkeypatch)

    briefings = [frame for frame in sent if isinstance(frame, BriefingReady)]
    assert len(briefings) == 1
    assert briefings[0].payload.spoken is False
    assert speaker.said == []


async def test_off_sends_nothing_at_all(
    connection: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC6."""
    Store(connection).tasks.add(a_task("email the professor"))

    settings = with_setting(Settings(), briefing="off")
    _, sent, speaker = await _collect(connection, settings, monkeypatch)

    assert [frame for frame in sent if isinstance(frame, BriefingReady)] == []
    assert speaker.said == []


async def test_nothing_due_still_sends_one_line(
    connection: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC2."""
    _, sent, _ = await _collect(connection, Settings(), monkeypatch)

    briefings = [frame for frame in sent if isinstance(frame, BriefingReady)]
    assert [line.kind for line in briefings[0].payload.lines] == ["greeting", "nothing"]


async def test_dismissing_stops_the_speech(
    connection: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC5: the shell's click reaches the speaker, not just the banner."""
    async with EventBus() as bus:
        session = _Session(bus)
        session.build(Settings(), connection)
        speaker = FakeSpeaker()
        monkeypatch.setattr(session, "speaker", speaker)

        await session.handle(BriefingDismissed())

        assert speaker.interrupted == 1
        await session.close()


async def _collect(
    connection: Connection, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> tuple[_Session, list[Frame], FakeSpeaker]:
    """Start a session, let the briefing happen, and hand back what it sent."""
    sent: list[Frame] = []
    speaker = FakeSpeaker()
    async with EventBus() as bus:
        session = _Session(bus)
        session.build(settings, connection)
        monkeypatch.setattr(session, "speaker", speaker)

        async def collect(frame: Frame) -> None:
            sent.append(frame)

        monkeypatch.setattr(session, "_send", collect)
        await session.handle(_hello())
        await _settle(session)
        await session.close()
    return session, sent, speaker
