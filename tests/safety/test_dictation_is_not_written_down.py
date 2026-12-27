"""Dictated words are typed and then forgotten (`F5-talk-to-type.md` §7).

> Dictated text is **not** stored as a command transcript [...]. Only the fact
> that a dictation happened, its length and its duration are recorded.

What people dictate is letters, messages and now and then a password. The
arguments of the call were masked from the start; the sentence they came from
was not, and it sits in the database, its backups and its exports for as long
as commands are kept.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from scout.audio import FORMAT, Capture, MemorySource
from scout.guard import Guard
from scout.ipc.protocol import Frame
from scout.pipeline import Pipeline
from scout.plugins import PluginHost
from scout.router import RuleRouter
from scout.sdk import Capabilities
from scout.store import Connection, apply_migrations, open_database
from scout.store.records import start_session
from scout.stt import Transcript

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"
KEY = "d" * 64
SECRET = "canary-5512"
SAID = f"my password is {SECRET}"
SPOKEN_FRAMES = 60


class Keyboard:
    def __init__(self) -> None:
        self.typed: list[str] = []

    async def type_text(self, text: str) -> int:
        self.typed.append(text)
        return len(text)


class Heard:
    name = "heard"

    async def transcribe(
        self, audio: bytes | bytearray, *, language: str | None = None
    ) -> Transcript:
        return Transcript(text=SAID, language="en-IN", confidence=0.9, stt_ms=1)


class Detector:
    """Speech first, then quiet, so that a capture ends by itself."""

    def __init__(self) -> None:
        self._heard = 0

    def is_speech(self, frame: bytes) -> bool:
        self._heard += 1
        return self._heard < SPOKEN_FRAMES

    def reset(self) -> None:
        self._heard = 0


def a_dictation() -> Capture:
    frame = b"\x20\x00" * FORMAT.frame_samples
    return Capture(MemorySource([frame] * 200), Detector())


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    return opened


@pytest.fixture
def keyboard() -> Keyboard:
    return Keyboard()


@pytest.fixture
def pipeline(connection: Connection, keyboard: Keyboard) -> Pipeline:
    guard = Guard()
    capabilities: dict[str, Any] = {"keyboard": keyboard}
    host = PluginHost(guard, Capabilities(**capabilities))
    host.load(PLUGINS / "dictation")

    async def send(frame: Frame) -> None:
        return None

    return Pipeline(
        transcriber=Heard(),
        send=send,
        host=host,
        router=RuleRouter(host.rules),
        guard=guard,
        connection=connection,
        session_id=start_session(connection, channel="voice"),
    )


def everything_stored(connection: Connection) -> str:
    """Every value of every row a turn can write."""
    return "\n".join(
        str(value)
        for table in ("commands", "messages", "actions")
        for row in connection.execute(f"SELECT * FROM {table}").fetchall()  # noqa: S608 - our names
        for value in tuple(row)
    )


async def test_what_was_dictated_is_typed_and_not_stored(
    pipeline: Pipeline, keyboard: Keyboard, connection: Connection
) -> None:
    outcomes = await pipeline.spoken(a_dictation(), dictation=True)

    assert outcomes.route == "dictation"
    assert any(SECRET in text for text in keyboard.typed)
    assert SECRET not in everything_stored(connection)


async def test_that_it_happened_and_its_length_are(
    pipeline: Pipeline, connection: Connection
) -> None:
    await pipeline.spoken(a_dictation(), dictation=True)

    [(transcript, status)] = [
        tuple(row) for row in connection.execute("SELECT transcript, status FROM commands")
    ]
    assert status == "ok"
    assert str(len(SAID)) in transcript
