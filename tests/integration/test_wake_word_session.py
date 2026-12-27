"""The wake word, run by the core (F1 §4, T3.36).

The listener, the gate and the detector were tested when they were built. What is
tested here is that the core starts them, obeys the same four rules while it runs,
and says so. No test opens a microphone: `tests/machine.py` would refuse it.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from tests.integration.conftest import FakeMachine

from scout import main as core
from scout.audio import FORMAT, AudioFormat, MicrophoneError, hands_free
from scout.audio.wake_word import WakeWordError
from scout.bus import EventBus
from scout.config import Settings
from scout.ipc import Frame
from scout.ipc import messages as m
from scout.main import _Session
from scout.pipeline import Outcomes
from scout.router import Decision
from scout.store import Connection, apply_migrations, open_database
from scout.stt import Transcript

pytestmark = pytest.mark.usefixtures("machine")

PHRASE = b"\x20\x4e" * FORMAT.frame_samples


class Room:
    """What every microphone opened here hears, and which are open."""

    def __init__(self) -> None:
        self.says: list[bytes] = []
        self.open: list[Ear] = []
        self.opened = 0
        self.broken = False


class Ear:
    def __init__(self, room: Room) -> None:
        self._room = room

    @property
    def audio_format(self) -> AudioFormat:
        return FORMAT

    async def __aenter__(self) -> Ear:
        if self._room.broken:
            raise MicrophoneError("the microphone could not be opened")
        self._room.open.append(self)
        self._room.opened += 1
        return self

    async def __aexit__(self, *_exception: object) -> None:
        self._room.open.remove(self)

    async def frames(self) -> AsyncIterator[bytes]:
        while True:
            await asyncio.sleep(0.001)
            yield self._room.says.pop(0) if self._room.says else FORMAT.silence()


class HearsThePhrase:
    name = "fake"

    def is_wake_word(self, frame: bytes) -> bool:
        return frame == PHRASE

    def is_speech(self, frame: bytes) -> bool:
        return False

    def reset(self) -> None:
        return None


class Desk:
    def __init__(self, session: _Session, sent: list[Frame], room: Room) -> None:
        self.session = session
        self.sent = sent
        self.room = room
        self.loaded = 0
        self.model_missing = False

    async def until(self, true: Callable[[], bool]) -> None:
        async with asyncio.timeout(5):
            while not true():  # noqa: ASYNC110 - what it waits for has no event
                await asyncio.sleep(0.005)

    async def hears_nothing_new(self) -> None:
        """Long enough for a listener that was wrongly running to open a device."""
        before = self.room.opened
        await asyncio.sleep(0.1)
        assert self.room.opened == before

    def said(self, key: str) -> list[Any]:
        return [
            frame.payload.value
            for frame in self.sent
            if isinstance(frame, m.SettingsChanged) and frame.payload.key == key
        ]

    @property
    def states(self) -> list[str]:
        return [frame.payload.state for frame in self.sent if isinstance(frame, m.StateChanged)]

    async def switch(self, key: str, value: object) -> None:
        await self.session.handle(m.SettingsSet(payload=m.SettingsSetPayload(key=key, value=value)))

    async def mute(self, muted: bool) -> None:
        await self.session.handle(m.MicMute(payload=m.MicMutePayload(muted=muted)))

    async def connect(self) -> None:
        await self.session.handle(
            m.Hello(
                payload=m.HelloPayload(token="t" * 43, client="desktop-shell", client_version="1")
            )
        )


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, "a" * 64)
    apply_migrations(opened, path)
    return opened


@pytest.fixture
async def desk(
    connection: Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Callable[[Settings], Any]]:
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    sent: list[Frame] = []
    room = Room()
    desks: list[Desk] = []

    async def keep(frame: Frame) -> bool:
        sent.append(frame)
        return True

    def load(settings: Settings) -> HearsThePhrase | None:
        made = desks[0]
        if made.model_missing:
            raise WakeWordError("a model is missing")
        made.loaded += 1
        return HearsThePhrase()

    monkeypatch.setattr(hands_free, "detector_for", load)
    monkeypatch.setattr(hands_free, "MicrophoneSource", lambda: Ear(room))
    monkeypatch.setattr(hands_free, "on_mains_power", lambda: True)
    monkeypatch.setattr(core, "MicrophoneSource", lambda: Ear(room))
    monkeypatch.setattr(core, "SileroVad", HearsThePhrase)

    async with EventBus() as bus:
        session = _Session(bus)
        desks.append(Desk(session, sent, room))
        monkeypatch.setattr(session, "_deliver", keep)
        monkeypatch.setattr(session, "_config_file", tmp_path / "config.toml")

        async def begin(settings: Settings, *, model_missing: bool = False) -> Desk:
            desks[0].model_missing = model_missing
            session.build(settings, connection)
            monkeypatch.setattr(session, "_config_file", tmp_path / "config.toml")
            await session.start()
            return desks[0]

        yield begin
        await session.close()
        assert not room.open, "closing the core closes the microphone"


ON = Settings(wake_word="bundled")


async def test_ac5_the_phrase_opens_a_capture(desk: Any) -> None:
    at = await desk(ON)
    await at.until(lambda: len(at.room.open) == 1)
    assert at.states == [], "listening for the phrase is not a command being heard"

    at.room.says.append(PHRASE)
    await at.until(lambda: "listening" in at.states)


@pytest.mark.parametrize(("wanted", "heard"), [(True, ["wake"]), (False, [])])
async def test_the_wake_chime_is_heard_once_unless_it_is_off(
    desk: Any, machine: FakeMachine, wanted: bool, heard: list[str]
) -> None:
    """08-design-system.md §6."""
    at = await desk(Settings(wake_word="bundled", chime_on_wake=wanted))
    at.room.says.append(PHRASE)
    await at.until(lambda: "listening" in at.states)
    assert machine.chimes == heard


@pytest.mark.parametrize(
    ("over", "heard"),
    [
        (Outcomes(uuid4(), "", "rule", "ok", total_ms=1), ["done"]),
        (Outcomes(uuid4(), "", "rule", "ok", total_ms=1, spoken=True), []),
        (Outcomes(uuid4(), "", "rule", "failed", total_ms=1), []),
        (Outcomes(uuid4(), "", "panel", "ok", total_ms=1), []),
    ],
)
async def test_the_done_chime_is_for_what_nothing_else_has_said(
    desk: Any, machine: FakeMachine, over: Outcomes, heard: list[str]
) -> None:
    at = await desk(Settings())
    route: Any = over.route
    await at.session._finished(over, Decision(route=route, reason="a test"))
    await asyncio.sleep(0)
    assert machine.chimes == heard


async def test_a_muted_scout_makes_no_sound(desk: Any, machine: FakeMachine) -> None:
    at = await desk(Settings())
    await at.mute(True)
    over = Outcomes(uuid4(), "", "rule", "ok", total_ms=1)
    await at.session._finished(over, Decision(route="rule", reason="a test"))
    await asyncio.sleep(0)
    assert machine.chimes == []


async def test_ac6_nothing_listens_until_it_is_asked_to(desk: Any) -> None:
    """Push-to-talk is the default: a new Scout opens no microphone by itself."""
    at = await desk(Settings())

    await at.hears_nothing_new()
    assert at.loaded == 0, "no model, no runtime, no audio"


async def test_turning_it_on_and_off_works_while_scout_runs(desk: Any) -> None:
    at = await desk(Settings())

    await at.switch("wake_word", "bundled")
    await at.until(lambda: len(at.room.open) == 1)

    await at.switch("wake_word", "off")
    await at.until(lambda: not at.room.open)
    await at.hears_nothing_new()


async def test_another_phrase_is_another_model_without_a_restart(desk: Any) -> None:
    at = await desk(ON)
    await at.until(lambda: len(at.room.open) == 1)

    await at.switch("wake_word", "custom:mine.onnx")
    await at.until(lambda: at.loaded == 2 and len(at.room.open) == 1)


async def test_ac7_mute_closes_the_microphone_and_unmute_opens_it(desk: Any) -> None:
    at = await desk(ON)
    await at.until(lambda: len(at.room.open) == 1)

    await at.mute(True)
    await at.until(lambda: not at.room.open)
    await at.hears_nothing_new()

    await at.mute(False)
    await at.until(lambda: len(at.room.open) == 1)


async def test_mute_ends_a_recording_that_is_going_on(desk: Any) -> None:
    """F1 §4.6: the device is released, and what was heard is not used."""
    at = await desk(Settings())
    heard: list[int] = []

    class Listens:
        name = "fake"

        async def transcribe(self, audio: bytes, *, language: str | None = None) -> Transcript:
            heard.append(len(audio))
            return Transcript(text="", language="en-IN", confidence=0.0, stt_ms=0.0)

    at.session.pipeline._transcriber = Listens()
    await at.session.handle(m.CaptureStart(payload=m.CaptureStartPayload(trigger="hotkey")))
    await at.until(lambda: len(at.room.open) == 1)

    await at.mute(True)
    await at.until(lambda: not at.room.open and at.states[-1] == "idle")
    assert sum(heard) == 0


async def test_it_stands_down_while_a_command_runs(desk: Any) -> None:
    at = await desk(ON)
    await at.until(lambda: len(at.room.open) == 1)
    seen: list[int] = []
    route = at.session.pipeline._route

    async def slowly(*args: Any, **options: Any) -> Any:
        await at.until(lambda: not at.room.open)
        seen.append(len(at.room.open))
        return await route(*args, **options)

    at.session.pipeline._route = slowly
    await at.session.handle(
        m.CommandSubmit(payload=m.CommandSubmitPayload(text="what are my tasks", session_id=None))
    )

    await at.until(lambda: bool(seen))
    await at.until(lambda: len(at.room.open) == 1)


async def test_ac8_a_microphone_that_will_not_open_is_said(desk: Any) -> None:
    at = await desk(Settings())
    at.room.broken = True

    await at.session.handle(m.CaptureStart(payload=m.CaptureStartPayload(trigger="hotkey")))
    await at.until(lambda: at.states[-1:] == ["idle"])

    said = [frame.payload for frame in at.sent if isinstance(frame, m.Error)]
    assert [(each.code, each.retryable) for each in said] == [("mic_unavailable", True)]


async def test_a_microphone_that_comes_back_is_listened_to_again(
    desk: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("scout.audio.listener.POLL_SECONDS", 0.02)
    at = await desk(ON)
    await at.until(lambda: len(at.room.open) == 1)
    at.room.broken = True
    await at.mute(True)
    await at.until(lambda: not at.room.open)

    await at.mute(False)
    await at.until(lambda: "unavailable" in at.said("wake_word.state"))
    at.room.broken = False
    await at.until(lambda: len(at.room.open) == 1)


async def test_a_missing_model_stops_the_wake_word_and_not_scout(desk: Any) -> None:
    at = await desk(ON, model_missing=True)
    await at.until(lambda: "unavailable" in at.said("wake_word.state"))

    at.model_missing = False
    await at.session.wake.apply(ON, again=True)
    await at.until(lambda: len(at.room.open) == 1)


async def test_the_shell_is_told_what_is_so(desk: Any) -> None:
    """A window that starts again has to draw the switches as they are."""
    at = await desk(ON)
    await at.until(lambda: at.said("wake_word.state")[-1:] == ["listening"])
    await at.mute(True)
    await at.until(lambda: at.said("wake_word.state")[-1:] == ["muted"])
    assert at.said("mic.muted")[-1] is True

    at.sent.clear()
    await at.connect()
    await at.until(lambda: bool(at.said("wake_word.state")))
    assert at.said("wake_word") == ["bundled"]
    assert at.said("mic.muted") == [True]
    assert at.said("wake_word.state") == ["muted"]
