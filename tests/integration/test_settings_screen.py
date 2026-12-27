"""The core half of the settings screen: what it is sent and what a change does (F18)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from tests.integration.conftest import FakeMachine

from scout.bus import EventBus
from scout.config import Settings, delete_secret, load_settings, secret_ref_for, write_secret
from scout.ipc import Frame
from scout.ipc import messages as m
from scout.main import _Session
from scout.store import Connection, apply_migrations, open_database
from scout.tts import Speaker

pytestmark = pytest.mark.usefixtures("machine")

KEY = "6" * 64
GROQ = secret_ref_for("provider", "groq")
SECRET = "gsk-not-a-real-key"


class Screen:
    def __init__(self, session: _Session, sent: list[Frame]) -> None:
        self.session = session
        self.sent = sent

    async def send(self, frame: Frame) -> Frame:
        await self.session.handle(frame)
        while self.session._turns:
            await asyncio.gather(*list(self.session._turns), return_exceptions=True)
        return frame

    async def set(self, key: str, value: object) -> Frame:
        return await self.send(m.SettingsSet(payload=m.SettingsSetPayload(key=key, value=value)))

    @property
    def lists(self) -> list[m.SettingsListed]:
        return [frame for frame in self.sent if isinstance(frame, m.SettingsListed)]

    def value(self, key: str) -> Any:
        return next(row.value for row in self.lists[-1].payload.settings if row.key == key)

    def answers(self) -> bool:
        """Whether there is a model to ask."""
        return self.session._provider is not None

    def has_key(self, kind: str) -> bool:
        return next(one.has_key for one in self.lists[-1].payload.providers if one.kind == kind)


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Any:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    yield opened
    opened.close()


@pytest.fixture
async def screen(
    connection: Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Screen]:
    sent: list[Frame] = []

    async def collect(frame: Frame) -> None:
        sent.append(frame)

    async with EventBus() as bus:
        session = _Session(bus)
        session.build(Settings(), connection)
        monkeypatch.setattr(session, "_send", collect)
        monkeypatch.setattr(session, "_config_file", tmp_path / "config.toml")
        screen = Screen(session, sent)
        await screen.send(
            m.Hello(
                payload=m.HelloPayload(
                    token="t" * 64, client="desktop-shell", client_version="0.0.1"
                )
            )
        )
        yield screen
        await session.close()


async def test_ac1_the_values_come_with_the_connection(screen: Screen) -> None:
    assert screen.lists
    assert screen.value("language") == "auto"
    assert screen.value("wake_word") == "off"


async def test_ac2_a_change_is_written_shown_and_still_there_after_a_restart(
    screen: Screen, tmp_path: Path
) -> None:
    await screen.set("language", "hinglish")

    assert screen.value("language") == "hinglish"
    written = await asyncio.to_thread(load_settings, tmp_path / "config.toml")
    assert written.language == "hinglish"


async def test_the_orb_is_where_it_was_left_after_a_restart(screen: Screen, tmp_path: Path) -> None:
    """F9 AC4, the half that is the core's. A second screen can be left of the first."""
    await screen.set("orb_position", [-1200, 40])

    assert list(screen.value("orb_position")) == [-1200, 40]
    written = await asyncio.to_thread(load_settings, tmp_path / "config.toml")
    assert written.orb_position == (-1200, 40)

    await screen.set("orb_position", [10**9, 0])
    assert list(screen.value("orb_position")) == [-1200, 40]


async def test_ac3_a_refusal_names_the_change_it_answers(screen: Screen) -> None:
    asked = await screen.set("speech_rate", 9)

    refused = [frame for frame in screen.sent if isinstance(frame, m.Error)][-1]
    assert refused.corr_id == asked.id
    assert refused.payload.code == "setting_refused"
    assert screen.value("speech_rate") == 1.0


async def test_ac5_a_key_is_seen_to_come_and_go_and_is_never_sent(screen: Screen) -> None:
    await screen.set("provider", "groq")
    assert not screen.has_key("groq")

    write_secret(GROQ, SECRET)
    await screen.send(m.SetupRefresh())
    assert screen.has_key("groq")
    assert screen.answers()

    delete_secret(GROQ)
    await screen.send(m.SetupRefresh())
    assert not screen.has_key("groq")
    assert not screen.answers(), "without a key it is not used any more"
    assert all(SECRET not in frame.model_dump_json() for frame in screen.sent)


async def test_the_voice_follows_its_switches(screen: Screen) -> None:
    class Quiet:
        def speak(self, text: str) -> Any:
            raise AssertionError("nothing is said here")

    speaker = screen.session.speaker = Speaker(Quiet())
    for on, length, sentences in ((False, "short", 1), (True, "normal", 2)):
        await screen.set("spoken_replies", on)
        await screen.set("reply_length", length)
        assert (speaker.enabled, speaker.sentences) == (on, sentences)


async def test_masking_and_humour_are_what_the_next_command_uses(screen: Screen) -> None:
    assert screen.session.pipeline is not None
    await screen.set("mask_sensitive", False)
    await screen.set("humour", False)

    now = screen.session.pipeline._settings()
    assert (now.mask_sensitive, now.humour) == (False, False)


async def test_starting_with_windows_is_done_at_once(
    screen: Screen, monkeypatch: pytest.MonkeyPatch, machine: FakeMachine
) -> None:
    asked: list[bool] = []

    async def tell_windows(settings: Settings) -> None:
        asked.append(settings.start_at_login)

    monkeypatch.setattr("scout.main._reconcile_autostart", tell_windows)
    await screen.set("start_at_login", True)
    assert asked == [True]
