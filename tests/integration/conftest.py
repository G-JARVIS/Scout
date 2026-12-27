"""A stand-in for the computer, for the tests that build the core's own session.

`_Session.build` gives the plugins the real Windows capabilities, which is
right for the program and wrong for a test: the click tests start the shipped
study mode, and that opened Notepad and a video on whoever's desktop ran them.
`machine` puts fakes where the session looks for them and keeps what was asked,
so a test can also say what *would* have happened.

`tests/machine.py` is the net under this. A new test that forgets the fixture
fails there rather than acting.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scout.capabilities.files import GrantedFolders
from scout.sdk import Capabilities
from scout.tts.chime import Chimes


class FakeMachine:
    """Every capability a session has, each call kept in the order it came."""

    def __init__(self) -> None:
        self.did: list[tuple[str, object]] = []
        self.folders: GrantedFolders | None = None
        """What the session made from the settings."""
        self.chimes: list[str] = []
        """The sounds it would have made."""
        self.capabilities = Capabilities(
            apps=_Apps(self),
            browser=_Browser(self),
            audio=_Audio(self),
            media=_Media(self),
            display=_Display(self),
            power=_Power(self),
            keyboard=_Keyboard(self),
        )
        """No clipboard and no screen: no session test needs either, and one that
        starts to should say what is on them."""


class _Part:
    def __init__(self, machine: FakeMachine) -> None:
        self._did = machine.did


class _Apps(_Part):
    async def launch(self, name: str) -> str:
        self._did.append(("launch", name))
        return name.title()


class _Browser(_Part):
    async def open(self, url: str) -> None:
        self._did.append(("open", url))


class _Audio(_Part):
    async def volume(self) -> int:
        return 50

    async def set_volume(self, percent: int) -> None:
        self._did.append(("volume", percent))


class _Media(_Part):
    async def press(self, key: str) -> None:
        self._did.append(("media", key))


class _Display(_Part):
    async def brightness(self) -> int:
        return 50

    async def set_brightness(self, percent: int) -> None:
        self._did.append(("brightness", percent))


class _Power(_Part):
    async def lock(self) -> None:
        self._did.append(("lock", None))

    async def shutdown(self, delay_seconds: int) -> None:
        self._did.append(("shutdown", delay_seconds))

    async def restart(self, delay_seconds: int) -> None:
        self._did.append(("restart", delay_seconds))


class _Keyboard(_Part):
    async def type_text(self, text: str) -> None:
        self._did.append(("type", text))


@pytest.fixture
def machine(monkeypatch: pytest.MonkeyPatch) -> FakeMachine:
    """What a `_Session` built in this test acts on, instead of the computer."""
    fake = FakeMachine()

    def capabilities(_cache_dir: Path, folders: GrantedFolders) -> Capabilities:
        fake.folders = folders
        return fake.capabilities

    monkeypatch.setattr("scout.main._capabilities", capabilities)
    # The voice is a capability in all but name: with a model installed, a
    # session built here would talk out of the speakers.
    monkeypatch.setattr("scout.main._speaker", lambda _settings: None)

    async def chime(chimes: Chimes, name: str) -> None:
        if chimes.wanted(name):
            fake.chimes.append(name)

    monkeypatch.setattr(Chimes, "play", chime)
    return fake
