"""The file on the website can only take something away (`07-quality.md` §9).

It reaches every Scout there is, so it is the widest road in. What stands in the way
is a signature, which the shell checks (`desktop/src-tauri/src/remote.rs`), and what
is checked here: that even a file which was signed cannot give anybody anything.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from scout.bus import EventBus
from scout.config import Settings
from scout.ipc import Frame
from scout.ipc import messages as m
from scout.main import _Session
from scout.remote import ENVIRONMENT
from scout.store import Connection, apply_migrations, open_database

pytestmark = pytest.mark.usefixtures("machine")


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, "d" * 64)
    apply_migrations(opened, path)
    return opened


class Core:
    def __init__(self, session: _Session, sent: list[Frame]) -> None:
        self.session = session
        self.sent = sent

    async def told(self, **fields: object) -> None:
        text = json.dumps({"serial": 2, **fields})
        await self.session.handle(m.RemoteConfigChanged(payload=m.RemoteConfigPayload(config=text)))

    @property
    def loaded(self) -> set[str]:
        assert self.session.host is not None
        return set(self.session.host.plugins)


@pytest.fixture
async def core(
    request: pytest.FixtureRequest,
    connection: Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[Core]:
    """A core, started with whatever the test says the shell left for it."""
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    left = getattr(request, "param", None)
    if left is not None:
        monkeypatch.setenv(ENVIRONMENT, json.dumps(left))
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
        yield Core(session, sent)
        await session.close()


@pytest.mark.parametrize(
    "core", [{"serial": 1, "disabled_plugins": [{"id": "files"}]}], indirect=True
)
async def test_a_blocked_plugin_never_loads(core: Core) -> None:
    assert "files" not in core.loaded
    assert "system" in core.loaded, "and nothing else is touched"


async def test_a_plugin_blocked_while_scout_runs_stops_answering(core: Core) -> None:
    assert core.session.pipeline is not None
    await core.told(disabled_plugins=[{"id": "system"}])

    await core.session.pipeline.typed("set the volume to 30")

    assert "system" not in core.loaded
    assert not [frame for frame in core.sent if isinstance(frame, m.ActionStarted)]
    listed = [frame for frame in core.sent if isinstance(frame, m.PluginsListed)][-1]
    (row,) = [row for row in listed.payload.plugins if row.plugin_id == "system"]
    assert row.state == "disabled"
    assert "known problem" in (row.problem or ""), "and the user is told why"


async def test_it_cannot_change_what_the_guard_or_the_user_decided(core: Core) -> None:
    """Everything somebody might try to put in it, in one file."""
    session = core.session
    assert session.plugins is not None
    assert session.host is not None
    session.plugins.set_enabled("files", enabled=False)
    before = session._settings
    tiers = {
        (plugin.manifest.id, tool.name): (tool.tier, tool.outside_effect)
        for plugin in session.host.plugins.values()
        for tool in plugin.manifest.tools
    }

    await core.told(
        flags={"suggestions": True, "files": True, "skip_confirmation": True},
        enabled_plugins=[{"id": "files"}],
        settings={"provider": "groq", "offline": False, "mask_sensitive": False},
        tiers={"system.set_volume": 0},
        permissions={"system": ["files.delete"]},
        update_url="https://example.test/update.json",
        plugins=[{"id": "extra", "code": "print()"}],
    )

    assert "files" not in core.loaded
    assert session._settings == before
    assert tiers == {
        (plugin.manifest.id, tool.name): (tool.tier, tool.outside_effect)
        for plugin in session.host.plugins.values()
        for tool in plugin.manifest.tools
    }


async def test_a_feature_it_allows_is_still_the_users_to_turn_off(core: Core) -> None:
    session = core.session
    assert session._settings is not None
    session._settings = session._settings.model_copy(update={"suggestions": False})
    await core.told(flags={"suggestions": True})
    assert not session._offers_wanted()

    session._settings = session._settings.model_copy(update={"suggestions": True})
    await core.told(flags={"suggestions": False})
    assert not session._offers_wanted()


async def test_a_file_that_was_damaged_blocks_nothing(core: Core) -> None:
    everything = core.loaded
    await core.session.handle(
        m.RemoteConfigChanged(payload=m.RemoteConfigPayload(config='{"serial": 2, "disabled'))
    )

    assert core.loaded == everything
