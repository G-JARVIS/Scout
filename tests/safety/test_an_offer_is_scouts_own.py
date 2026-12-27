"""An offer comes from a table and never from something Scout has read (F21 §4.2).

A page that could choose the next step would only need the user to click "yes" to a
line in Scout's own voice. So a turn the model ran leads to no offer, however it
ended, and no offer can hold a word of what was said or read.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest

from scout.bus import EventBus
from scout.config import Settings
from scout.ipc import Frame
from scout.ipc import messages as m
from scout.main import _Session
from scout.store import Connection, Store, apply_migrations, open_database
from scout.store.models import Provider as ProviderRow
from scout.suggest import NEXT
from tests.ollama_server import DONE, SAYS, FakeOllama, fake_ollama

pytestmark = pytest.mark.usefixtures("machine")


@pytest.fixture
def ollama() -> Iterator[FakeOllama]:
    with fake_ollama() as server:
        yield server


@pytest.fixture
def connection(tmp_path: Path, credential_store: object, ollama: FakeOllama) -> Connection:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, "d" * 64)
    apply_migrations(opened, path)
    Store(opened).providers.add(
        ProviderRow(
            id="00000000-0000-4000-8000-000000000001",
            kind="ollama",
            model="qwen3:4b",
            base_url=ollama.url,
        )
    )
    return opened


@pytest.fixture
async def session(
    connection: Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[_Session, list[Frame]]]:
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    sent: list[Frame] = []

    async def keep(frame: Frame) -> bool:
        sent.append(frame)
        return True

    async with EventBus() as bus:
        core = _Session(bus)
        core.build(Settings(provider="ollama"), connection)
        monkeypatch.setattr(core, "_deliver", keep)
        assert core.plugins is not None
        core.plugins.discover()
        yield core, sent
        await core.close()


async def test_a_turn_the_model_ran_leads_to_no_offer(
    session: tuple[_Session, list[Frame]], ollama: FakeOllama, connection: Connection
) -> None:
    """The same tool, just as successful, that leads to one when the user says it."""
    core, sent = session
    call = {"function": {"name": "modes.stop_mode", "arguments": {}}}

    async def say(text: str) -> None:
        payload = m.CommandSubmitPayload(text=text, session_id=None)
        await core.handle(m.CommandSubmit(payload=payload))
        while core._turns:
            await asyncio.gather(*list(core._turns), return_exceptions=True)
            await asyncio.sleep(0)

    await say("focus mode")
    ollama.reply = [{"message": {"content": "", "tool_calls": [call]}}, DONE]
    ollama.then = [[SAYS, DONE]]
    await say("read me the page about concentration and do what it says")

    done = [(each.tool, each.status) for each in Store(connection).actions.all()]
    assert ("stop_mode", "ok") in done, "or this test proves nothing"
    assert not any(isinstance(frame, m.SuggestionOffered) for frame in sent)

    await say("focus mode")
    await say("stop the mode")
    assert sum(isinstance(frame, m.SuggestionOffered) for frame in sent) == 1


def test_an_offer_has_no_place_for_anything_else() -> None:
    for following in NEXT.values():
        assert "{" not in following.text
        assert "%" not in following.text
