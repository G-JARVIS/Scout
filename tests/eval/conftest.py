"""What a golden command runs against (T2.23).

The capabilities here are the real ones wherever a real one can run on a test
machine -- `StoredTasks` and `Keeper` against a temporary encrypted database,
and `ModeRunner` over the same plugin host -- because a fake that answers
"fine" to everything turns the evaluation suite into a test of the fakes. What
is doubled is only what touches the laptop itself: the clipboard, the screen,
the keyboard, the apps and the browser.

The two seeded tasks and the one seeded memory are the state the golden set
assumes a user has. A command like "mark the form task as done" means nothing
without a form task, and a recording cannot carry its id: the ids are made when
the row is inserted, so `recordings.yaml` names them `FORM_TASK_ID` and
`BANK_TASK_ID` and the harness substitutes them.
"""

from __future__ import annotations

import asyncio
import zlib
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from scout.capabilities.tasks import StoredTasks
from scout.guard import Guard
from scout.memory import DIMENSIONS, Keeper
from scout.modes import ModeRunner
from scout.plugins import PluginHost
from scout.sdk import Capabilities
from scout.store import Connection, apply_migrations, open_database

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"
KEY = "e" * 64
NOW = datetime(2026, 12, 26, 9, 30, tzinfo=UTC)


class FakeApps:
    def __init__(self) -> None:
        self.launched: list[str] = []

    async def launch(self, name: str) -> str:
        self.launched.append(name)
        return name.title()


class FakeBrowser:
    def __init__(self) -> None:
        self.opened: list[str] = []

    async def open(self, url: str) -> None:
        self.opened.append(url)


class FakeClipboard:
    """Holds the text a golden command says the user copied."""

    def __init__(self, text: str = "WindowsError 0x80070005: access is denied") -> None:
        self.text = text
        self.written: list[str] = []

    async def read(self) -> str:
        return self.text

    async def write(self, text: str) -> None:
        self.written.append(text)
        self.text = text


class FakeScreen:
    """Writes a real file, so the disclosure has something to be about."""

    def __init__(self, cache: Path) -> None:
        self.cache = cache
        self.shots: list[Path] = []

    async def title(self) -> str:
        return "Permissions - Settings"

    async def capture(self, scope: str = "window") -> Any:
        return await asyncio.to_thread(self._write, scope)

    async def discard(self, shot: Any) -> None:
        await asyncio.to_thread(Path(shot.path).unlink, True)

    def _write(self, scope: str) -> Any:
        self.cache.mkdir(parents=True, exist_ok=True)
        path = self.cache / f"shot-{len(self.shots)}.png"
        path.write_bytes(b"\x89PNG\r\n\x1a\n")
        self.shots.append(path)
        return SimpleNamespace(path=path, width=800, height=600, title="Settings", scope=scope)


class FakeKeyboard:
    def __init__(self) -> None:
        self.typed: list[str] = []

    async def type_text(self, text: str) -> None:
        self.typed.append(text)


class FakeAudio:
    def __init__(self) -> None:
        self.level = 40

    async def volume(self) -> int:
        return self.level

    async def set_volume(self, percent: int) -> None:
        self.level = percent


class FakeMedia:
    def __init__(self) -> None:
        self.pressed: list[str] = []

    async def press(self, key: str) -> None:
        self.pressed.append(key)


class Embedder:
    """Words to slots, the same way every run (`crc32`, never `hash`)."""

    async def embed(self, text: str) -> list[float]:
        vector = [0.0] * DIMENSIONS
        for word in text.casefold().split():
            vector[zlib.crc32(word.encode("utf-8")) % DIMENSIONS] += 1.0
        return vector


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Iterator[Connection]:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    yield opened
    opened.close()


@pytest.fixture
def clipboard() -> FakeClipboard:
    return FakeClipboard()


@pytest.fixture
def keyboard() -> FakeKeyboard:
    return FakeKeyboard()


@pytest.fixture
def screen(tmp_path: Path) -> FakeScreen:
    return FakeScreen(tmp_path / "cache")


@pytest.fixture
def apps() -> FakeApps:
    return FakeApps()


@pytest.fixture
def browser() -> FakeBrowser:
    return FakeBrowser()


@pytest.fixture
async def host(  # noqa: PLR0917 - one fixture per capability the shipped plugins use
    connection: Connection,
    clipboard: FakeClipboard,
    keyboard: FakeKeyboard,
    screen: FakeScreen,
    apps: FakeApps,
    browser: FakeBrowser,
) -> PluginHost:
    """Every shipped plugin, over the real Guard."""
    guard = Guard()
    host = PluginHost(
        guard,
        Capabilities(
            apps=apps,
            browser=browser,
            clipboard=clipboard,
            screen=screen,
            keyboard=keyboard,
            audio=FakeAudio(),
            media=FakeMedia(),
            tasks=StoredTasks(connection, clock=lambda: NOW),
            memory=Keeper(connection, embedder=Embedder(), clock=lambda: NOW),
        ),
    )
    host.load_all(PLUGINS)
    host.capabilities = Capabilities(
        **{
            **{
                name: getattr(host.capabilities, name)
                for name in (
                    "apps",
                    "browser",
                    "clipboard",
                    "screen",
                    "keyboard",
                    "audio",
                    "media",
                    "tasks",
                    "memory",
                )
            },
            "modes": ModeRunner(host, guard, connection=connection),
        }
    )
    return host


@pytest.fixture
async def seeded(host: PluginHost) -> dict[str, str]:
    """The state the golden set assumes: two open tasks and one memory.

    Through the capabilities rather than by insert, so the ids are made the way
    a real one would be and the rows carry whatever the capability derives.
    """
    tasks = host.capabilities.tasks
    memory = host.capabilities.memory
    assert tasks is not None
    assert memory is not None
    form = await tasks.add("submit the fee receipt form", remind_at="at six")
    bank = await tasks.add("call the bank", remind_at="tomorrow at ten")
    await memory.remember("my editor is vs code", kind="preference")
    return {"FORM_TASK_ID": form.id, "BANK_TASK_ID": bank.id}
