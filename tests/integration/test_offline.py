"""The offline switch, from the frame to the server that answers (F22, T3.14)."""

from __future__ import annotations

import asyncio
import tomllib
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
from tests.ollama_server import FakeOllama, fake_ollama, hosts_spoken_to

from scout import offline
from scout.brain import ProviderError
from scout.bus import EventBus
from scout.config import Settings, secret_ref_for, write_secret
from scout.ipc import Frame
from scout.ipc import messages as m
from scout.main import _Session
from scout.store import Connection, Store, apply_migrations, open_database
from scout.store.models import Provider as ProviderRow

pytestmark = pytest.mark.usefixtures("machine")

KEY = "a" * 64
QUESTION = "why is the sky blue in the evening"


@pytest.fixture
def ollama() -> Iterator[FakeOllama]:
    with fake_ollama() as server:
        yield server


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    return opened


class Desk:
    def __init__(self, session: _Session, sent: list[Frame], config: Path) -> None:
        self.session = session
        self.sent = sent
        self.config = config

    async def send(self, frame: Frame) -> None:
        await self.session.handle(frame)
        while self.session._turns:
            await asyncio.gather(*list(self.session._turns), return_exceptions=True)
            await asyncio.sleep(0)  # a finished one is only forgotten on the next pass

    async def switch(self, key: str, value: object) -> None:
        await self.send(m.SettingsSet(payload=m.SettingsSetPayload(key=key, value=value)))

    async def say(self, text: str) -> m.CommandFinishedPayload:
        await self.send(submit(text))
        return self.last(m.CommandFinished).payload

    def last[FrameT: Frame](self, kind: type[FrameT]) -> FrameT:
        return [frame for frame in self.sent if isinstance(frame, kind)][-1]

    @property
    def shown(self) -> m.ProviderChangedPayload:
        return self.last(m.ProviderChanged).payload

    def settings_file(self) -> dict[str, Any]:
        return tomllib.loads(self.config.read_text("utf-8")) if self.config.exists() else {}


def submit(text: str) -> m.CommandSubmit:
    return m.CommandSubmit(payload=m.CommandSubmitPayload(text=text, session_id=None))


@pytest.fixture
async def desk(
    connection: Connection,
    ollama: FakeOllama,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[Desk]:
    """A core that uses a cloud model and cloud speech, with Ollama beside it."""
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(offline, "installed_memory", lambda: 32)
    write_secret(secret_ref_for("provider", "gemini"), "AIza-not-a-real-key")
    write_secret(secret_ref_for("provider", "groq"), "gsk_" + "a" * 48)
    Store(connection).providers.add(
        ProviderRow(
            id="00000000-0000-4000-8000-000000000001",
            kind="ollama",
            model="gone:1b",
            base_url=ollama.url,
        )
    )
    sent: list[Frame] = []

    async def keep(frame: Frame) -> bool:
        sent.append(frame)
        return True

    async with EventBus() as bus:
        session = _Session(bus)
        session.build(Settings(provider="gemini", stt_engine="groq"), connection)
        monkeypatch.setattr(session, "_deliver", keep)
        monkeypatch.setattr(session, "_config_file", tmp_path / "config.toml")
        assert session.plugins is not None
        session.plugins.discover()
        yield Desk(session, sent, tmp_path / "config.toml")
        await session.close()


async def test_ac1_ac2_the_switch_moves_everything_here(
    desk: Desk, ollama: FakeOllama, monkeypatch: pytest.MonkeyPatch
) -> None:
    spoken = hosts_spoken_to(monkeypatch)
    await desk.switch("offline", True)

    assert desk.shown.offline
    assert desk.shown.local
    assert desk.shown.speech_local
    assert desk.shown.name == "ollama/qwen3:4b on this laptop"
    assert desk.shown.note is None
    assert desk.session.offline, "and so `hello.ok` says it"

    finished = await desk.say(QUESTION)

    assert finished.status == "ok"
    assert "It is on your laptop." in repr(desk.sent)
    assert QUESTION in str(ollama.asked[-1]["messages"])
    assert set(spoken) == {"127.0.0.1"}


async def test_turning_it_off_brings_back_what_was_there(desk: Desk) -> None:
    await desk.switch("offline", True)
    saved = desk.settings_file()
    assert (saved["provider"], saved["stt_engine"]) == ("gemini", "groq"), "it lies over them"

    await desk.switch("offline", False)

    assert not desk.shown.offline
    assert not desk.shown.local
    assert not desk.shown.speech_local
    assert (desk.shown.name or "").startswith("gemini")


async def test_ac3_ollama_stopping_is_said_and_nothing_else_is_asked(
    desk: Desk, ollama: FakeOllama, monkeypatch: pytest.MonkeyPatch
) -> None:
    spoken = hosts_spoken_to(monkeypatch)
    await desk.switch("offline", True)
    ollama.reply = [{"message": {"content": "It is"}}, {"error": "the runner stopped"}]

    finished = await desk.say(QUESTION)

    assert finished.status == "failed"
    assert set(spoken) == {"127.0.0.1"}
    assert (await desk.say("volume 30")).status == "ok", "AC4: a rule needs no model"


@pytest.mark.parametrize(
    ("missing", "says"),
    [
        ({"models": []}, "can use tools"),
        ({"models": [{"name": "big:cloud"}]}, "can use tools"),
        ({"capabilities": ["completion"]}, "can use tools"),
    ],
)
async def test_ac5_nothing_changes_when_something_is_missing(
    desk: Desk, ollama: FakeOllama, missing: dict[str, Any], says: str
) -> None:
    for name, value in missing.items():
        setattr(ollama, name, value)

    await desk.switch("offline", True)

    problem = desk.last(m.Error).payload
    assert problem.code == "provider_unavailable"
    assert says in problem.message
    assert not desk.session.offline
    assert desk.settings_file() == {}
    assert not any(isinstance(frame, m.SettingsChanged) for frame in desk.sent)


async def test_ac6_a_small_laptop_is_warned_and_may_go_on(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(offline, "installed_memory", lambda: 8)
    await desk.switch("offline", True)
    assert desk.shown.offline
    assert "8 GB" in (desk.shown.note or "")


async def test_ac7_an_ollama_on_another_computer_is_not_offline(
    desk: Desk, connection: Connection
) -> None:
    row = Store(connection).providers.of_kind("ollama")
    assert row is not None
    Store(connection).providers.update(row.id, base_url="http://192.168.1.5:11434")

    await desk.switch("offline", True)
    assert "another computer" in desk.last(m.Error).payload.message
    assert not desk.session.offline

    await desk.switch("provider", "ollama")
    assert not desk.shown.local
    assert desk.shown.name == "ollama/gone:1b at 192.168.1.5:11434"


async def test_a_turn_that_is_running_does_not_outlive_the_change(
    desk: Desk, ollama: FakeOllama
) -> None:
    """It holds the provider it began with, and a question about sharing the
    screen would name the new one."""
    await desk.switch("offline", True)
    ollama.release.clear()
    await desk.session.handle(submit(QUESTION))
    assert await asyncio.to_thread(ollama.arrived.wait, 5)

    await desk.switch("offline", False)

    assert desk.last(m.CommandFinished).payload.status == "cancelled"


async def test_a_key_stored_during_setup_works_without_a_restart(
    desk: Desk, connection: Connection
) -> None:
    desk.session._provider = None
    await desk.send(m.SetupRefresh())
    assert (desk.shown.name or "").startswith("gemini")


async def test_the_first_time_there_is_no_row_and_one_is_made(
    connection: Connection, ollama: FakeOllama, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(offline, "OLLAMA_URL", ollama.url)
    monkeypatch.setattr(offline, "installed_memory", lambda: 16)

    assert await offline.prepare(connection) is None

    row = Store(connection).providers.of_kind("ollama")
    assert row is not None
    assert row.model == "qwen3:4b"
    assert not row.is_default, "it is not what somebody gets who turns the switch off"


async def test_not_running_is_said(connection: Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    with fake_ollama() as gone:
        url = gone.url
    monkeypatch.setattr(offline, "OLLAMA_URL", url)
    with pytest.raises(ProviderError, match="not running"):
        await offline.prepare(connection)
