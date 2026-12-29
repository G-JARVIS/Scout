"""First-run setup, over the real session (T2.41).

`07-quality.md` §12's seven steps, as the shell actually walks them: connect,
be told what is missing, answer one step at a time, and be told what is left.
The unit tests cover where each answer is written; this covers the part that
only exists once the pieces are together -- that a connecting shell is told at
all, that an answer changes what it is told next, and that the one step which
cannot go over IPC is not attempted over IPC.

The core's own `_Session` answers here. A stand-in would prove nothing: the
question is whether a core with no provider, no name and no speech model can
run a wizard, and that is exactly the core a new user has.
"""

from __future__ import annotations

import asyncio
import urllib.request
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from scout.bus import EventBus
from scout.config import Settings, secret_ref_for, write_secret
from scout.ipc import Frame
from scout.ipc.messages import (
    Error,
    Hello,
    HelloPayload,
    ModelsEnsure,
    ModelsProgress,
    ModelsReady,
    SettingsChanged,
    SettingsSet,
    SettingsSetPayload,
    SetupCompleted,
    SetupRefresh,
    SetupStatus,
)
from scout.main import _Session
from scout.models import Model
from scout.store import Connection, Store, apply_migrations, open_database

pytestmark = pytest.mark.usefixtures("machine")
"""Every session here is the core's own; the computer it acts on is not."""

KEY = "6" * 64
GEMINI = secret_ref_for("provider", "gemini")

A_MODEL = Model(
    name="tiny",
    file="tiny.onnx",
    url="https://example.test/tiny.onnx",
    sha256="c" * 64,
    expected_bytes=12,
)
BYTES = b"a tiny model"


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    return opened


@pytest.fixture
def one_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A registry of one pinned model, not installed, served from memory."""
    installed = tmp_path / "models" / A_MODEL.file

    class Response:
        def __init__(self) -> None:
            self._at = 0

        def read(self, size: int = -1) -> bytes:
            chunk = BYTES[self._at :] if size < 0 else BYTES[self._at : self._at + size]
            self._at += len(chunk)
            return chunk

        def __enter__(self) -> Response:
            return self

        def __exit__(self, *_: object) -> None:
            return None

    monkeypatch.setattr("scout.models.required", lambda registry=None: [A_MODEL])  # noqa: ARG005
    monkeypatch.setattr("scout.models.destination", lambda model: installed)  # noqa: ARG005
    monkeypatch.setattr("scout.models.digest_of", lambda path: A_MODEL.sha256)  # noqa: ARG005
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda request, timeout=0, context=None: Response(),  # noqa: ARG005
    )
    return installed


class Shell:
    """A shell that connects, answers, and keeps what it was sent."""

    def __init__(self, session: _Session, sent: list[Frame]) -> None:
        self.session = session
        self.sent = sent

    async def send(self, frame: Frame) -> None:
        await self.session.handle(frame)
        await self.settle()

    async def settle(self) -> None:
        for _ in range(200):
            if not self.session._turns:
                return
            await asyncio.gather(*list(self.session._turns), return_exceptions=True)
        raise AssertionError("the session never finished its work")

    @property
    def statuses(self) -> list[SetupStatus]:
        return [frame for frame in self.sent if isinstance(frame, SetupStatus)]

    @property
    def latest(self) -> SetupStatus:
        assert self.statuses, "the shell was never told what setup needs"
        return self.statuses[-1]


@pytest.fixture
async def shell(
    connection: Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Shell]:
    sent: list[Frame] = []

    async def collect(frame: Frame) -> None:
        sent.append(frame)

    async with EventBus() as bus:
        session = _Session(bus)
        session.build(Settings(), connection)
        monkeypatch.setattr(session, "_send", collect)
        monkeypatch.setattr(session, "_config_file", tmp_path / "config.toml")
        shell = Shell(session, sent)
        await shell.send(
            Hello(
                payload=HelloPayload(token="t" * 64, client="desktop-shell", client_version="0.0.1")
            )
        )
        yield shell
        await session.close()


# --- Step 1: the shell connects and is told what is missing ------------------


async def test_a_connecting_shell_is_told_what_setup_needs(shell: Shell, one_model: Path) -> None:
    status = shell.latest.payload

    assert "name" in status.remaining
    assert "provider" in status.remaining
    assert status.display_name == ""
    assert status.has_key is False


async def test_the_status_carries_no_key_only_whether_there_is_one(
    shell: Shell, one_model: Path
) -> None:
    """A fact about the keyring is not a key.

    Asserted because this is the frame most likely to grow a "so the shell can
    show it" field one day, and `04-security-privacy.md` §2 says no.
    """
    fields = set(type(shell.latest.payload).model_fields)

    assert "has_key" in fields
    assert not [name for name in fields if "key" in name and name != "has_key"]


# --- Steps 2 and 3: name, language, hotkey ----------------------------------


async def test_entering_a_name_answers_that_step(shell: Shell, one_model: Path) -> None:
    await shell.send(
        SettingsSet(payload=SettingsSetPayload(key="profile.display_name", value="Gandharva"))
    )

    assert shell.latest.payload.display_name == "Gandharva"
    assert "name" not in shell.latest.payload.remaining


async def test_a_setting_that_was_written_is_echoed_back(shell: Shell, one_model: Path) -> None:
    await shell.send(
        SettingsSet(payload=SettingsSetPayload(key="hotkey", value="ctrl+shift+space"))
    )

    changes = [frame for frame in shell.sent if isinstance(frame, SettingsChanged)]
    assert changes[-1].payload.key == "hotkey"
    assert changes[-1].payload.value == "ctrl+shift+space"


async def test_the_hotkey_reaches_the_settings_file(
    shell: Shell, one_model: Path, tmp_path: Path
) -> None:
    await shell.send(
        SettingsSet(payload=SettingsSetPayload(key="hotkey", value="ctrl+shift+space"))
    )

    written = await asyncio.to_thread((tmp_path / "config.toml").read_text, encoding="utf-8")
    assert "ctrl+shift+space" in written


async def test_a_setting_the_shell_may_not_change_is_refused_and_said_so(
    shell: Shell, one_model: Path
) -> None:
    await shell.send(SettingsSet(payload=SettingsSetPayload(key="database.key", value="x")))

    errors = [frame for frame in shell.sent if isinstance(frame, Error)]
    assert errors, "a refused setting is reported, not dropped"
    assert "not a setting" in errors[-1].payload.message


# --- Step 4: the key, which does not travel over IPC ------------------------


async def test_a_key_stored_outside_ipc_is_noticed_when_asked(
    shell: Shell, one_model: Path
) -> None:
    """The shell writes the key through `scout keys set --stdin`, so the core
    only learns of it when it looks: `setup.refresh` is that look."""
    write_secret(GEMINI, "AIza-not-a-real-key")

    await shell.send(SetupRefresh())

    assert shell.latest.payload.has_key is True
    assert "provider" not in shell.latest.payload.remaining


async def test_going_offline_answers_the_step(
    shell: Shell, one_model: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def found(_: Connection) -> None:
        """There is a model in Ollama, and enough memory for it."""

    monkeypatch.setattr("scout.offline.prepare", found)
    await shell.send(SettingsSet(payload=SettingsSetPayload(key="offline", value=True)))

    assert shell.latest.payload.offline is True
    assert "provider" not in shell.latest.payload.remaining


# --- Step 5: the models, with progress --------------------------------------


async def test_the_models_are_downloaded_with_progress(shell: Shell, one_model: Path) -> None:
    await shell.send(ModelsEnsure())

    progress = [frame for frame in shell.sent if isinstance(frame, ModelsProgress)]
    ready = [frame for frame in shell.sent if isinstance(frame, ModelsReady)]
    assert progress, "the wizard has a progress bar to fill"
    assert progress[0].payload.of == 1
    assert ready[-1].payload.installed == ("tiny",)
    assert ready[-1].payload.error is None
    assert await asyncio.to_thread(one_model.read_bytes) == BYTES


async def test_the_model_step_closes_once_they_are_installed(shell: Shell, one_model: Path) -> None:
    await shell.send(ModelsEnsure())

    assert shell.latest.payload.models_missing == ()
    assert "models" not in shell.latest.payload.remaining


async def test_a_failed_download_says_so_rather_than_stalling(
    shell: Shell, one_model: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The wizard's worst case: no network, half-way through setup."""

    def broken(request: object, timeout: float = 0, **_options: object) -> object:
        raise OSError("the network went away")

    monkeypatch.setattr(urllib.request, "urlopen", broken)

    await shell.send(ModelsEnsure())

    ready = [frame for frame in shell.sent if isinstance(frame, ModelsReady)]
    assert ready[-1].payload.installed == ()
    assert ready[-1].payload.still_missing == ("tiny",)
    assert "network went away" in str(ready[-1].payload.error)


# --- Steps 6 and 7, and the end ---------------------------------------------


async def test_finishing_the_wizard_is_recorded(shell: Shell, one_model: Path) -> None:
    """The privacy screen and the demo leave no trace of their own, so the
    shell says when they are done and the core writes that down."""
    await shell.send(SettingsSet(payload=SettingsSetPayload(key="profile.display_name", value="G")))
    write_secret(GEMINI, "AIza-not-a-real-key")
    await shell.send(ModelsEnsure())

    await shell.send(SetupCompleted())

    assert shell.latest.payload.remaining == ()
    assert shell.latest.payload.completed_version is not None
    connection = shell.session._connection
    assert connection is not None
    assert Store(connection).settings.value("setup.completed") is not None


async def test_a_shell_that_reconnects_is_told_again(shell: Shell, one_model: Path) -> None:
    """Unlike the briefing, which happens once a run: a shell that restarted
    half-way through setup has to pick the step back up."""
    before = len(shell.statuses)

    await shell.send(
        Hello(payload=HelloPayload(token="t" * 64, client="desktop-shell", client_version="0.0.1"))
    )

    assert len(shell.statuses) > before


async def test_a_refused_setting_names_no_command(shell: Shell, one_model: Path) -> None:
    """A refused setting is not about a command, so the error carries no id.

    The panel groups errors by command where there is one; a settings screen's
    refusal belongs to the screen, and an id borrowed from the last command
    would attach it to something the user was not doing.
    """
    await shell.send(SettingsSet(payload=SettingsSetPayload(key="nope.at.all", value=1)))

    errors = [frame for frame in shell.sent if isinstance(frame, Error)]
    assert errors[-1].payload.command_id is None
    assert errors[-1].payload.retryable is False
