"""An offer, from the command before it to the row after it (F21, T3.13)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import uuid4

import pytest

from scout.bus import EventBus
from scout.config import Settings
from scout.ipc import Frame
from scout.ipc import messages as m
from scout.main import _Session
from scout.store import Connection, Store, apply_migrations, open_database

pytestmark = pytest.mark.usefixtures("machine")


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, "c" * 64)
    apply_migrations(opened, path)
    return opened


class Desk:
    def __init__(self, session: _Session, sent: list[Frame], connection: Connection) -> None:
        self.session = session
        self.sent = sent
        self.store = Store(connection)

    async def send(self, frame: Frame) -> None:
        await self.session.handle(frame)
        while self.session._turns:
            await asyncio.gather(*list(self.session._turns), return_exceptions=True)
            await asyncio.sleep(0)  # a finished one is only forgotten on the next pass

    async def say(self, text: str) -> None:
        await self.send(m.CommandSubmit(payload=m.CommandSubmitPayload(text=text, session_id=None)))

    async def answer(self, offer: m.SuggestionOffered, *, accepted: bool) -> None:
        await self.send(
            m.SuggestionAnswered(
                payload=m.SuggestionAnsweredPayload(
                    suggestion_id=offer.payload.suggestion_id, accepted=accepted
                )
            )
        )

    @property
    def offers(self) -> list[m.SuggestionOffered]:
        return [frame for frame in self.sent if isinstance(frame, m.SuggestionOffered)]


@pytest.fixture
async def desk(
    connection: Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Desk]:
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    sent: list[Frame] = []

    async def keep(frame: Frame) -> bool:
        sent.append(frame)
        return True

    async with EventBus() as bus:
        session = _Session(bus)
        session.build(Settings(), connection)
        monkeypatch.setattr(session, "_deliver", keep)
        monkeypatch.setattr(session, "_config_file", tmp_path / "config.toml")
        assert session.plugins is not None
        session.plugins.discover()
        yield Desk(session, sent, connection)
        await session.close()


async def leave_a_mode(desk: Desk) -> m.SuggestionOffered:
    await desk.say("focus mode")
    await desk.say("stop the mode")
    (offer,) = desk.offers
    return offer


async def test_ac1_ac4_ac6_an_offer_is_taken_and_leads_to_no_other(desk: Desk) -> None:
    offer = await leave_a_mode(desk)
    finished = [i for i, frame in enumerate(desk.sent) if isinstance(frame, m.CommandFinished)]
    assert finished[-1] < desk.sent.index(offer), "the command never waits for its offer"
    before = len(desk.store.commands.all())

    await desk.answer(offer, accepted=True)

    commands = desk.store.commands.all()
    assert len(commands) == before + 1
    assert [each.status for each in commands if "suggestion" in each.transcript] == ["ok"]
    assert "list_tasks" in {each.tool for each in desk.store.actions.all()}, "it is in the log"
    assert [row.accepted for row in desk.store.suggestions.all()] == [True]
    assert len(desk.offers) == 1


async def test_ac7_the_microphone_is_not_opened_for_an_answer(desk: Desk) -> None:
    offer = await leave_a_mode(desk)
    after = desk.sent[desk.sent.index(offer) :]
    assert not any(
        isinstance(frame, m.StateChanged) and frame.payload.state == "listening" for frame in after
    )


async def test_the_next_command_closes_the_offer(desk: Desk) -> None:
    offer = await leave_a_mode(desk)
    await desk.say("volume 30")
    before = len(desk.store.commands.all())

    await desk.answer(offer, accepted=True)

    assert len(desk.store.commands.all()) == before
    assert [row.accepted for row in desk.store.suggestions.all()] == [None], "ignored"


async def test_a_made_up_id_runs_nothing(desk: Desk) -> None:
    offer = await leave_a_mode(desk)
    before = len(desk.store.commands.all())
    made_up = offer.model_copy(
        update={"payload": offer.payload.model_copy(update={"suggestion_id": uuid4()})}
    )
    await desk.answer(made_up, accepted=True)
    assert len(desk.store.commands.all()) == before


async def test_ac8_the_switch_stops_them_and_closes_the_one_on_screen(desk: Desk) -> None:
    offer = await leave_a_mode(desk)
    await desk.send(m.SettingsSet(payload=m.SettingsSetPayload(key="suggestions", value=False)))
    before = len(desk.store.commands.all())
    await desk.answer(offer, accepted=True)
    assert len(desk.store.commands.all()) == before

    desk.store.suggestions.delete(str(offer.payload.suggestion_id))
    await desk.say("focus mode")
    await desk.say("stop the mode")
    assert len(desk.offers) == 1
    assert desk.store.suggestions.all() == []


async def test_a_shell_that_connects_is_told_whether_they_are_on(desk: Desk) -> None:
    await desk.session._send_state()
    told = [frame.payload for frame in desk.sent if isinstance(frame, m.SettingsChanged)]
    assert [each.value for each in told if each.key == "suggestions"] == [True]
