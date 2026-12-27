"""At most one next step, and only when it is safe to offer (F21, T3.13)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from structlog.testing import capture_logs

from scout.guard import Confirmation, Guard, Tier
from scout.ipc import Frame
from scout.ipc import messages as m
from scout.pipeline import Outcomes, Pipeline
from scout.plugins import PluginHost
from scout.router import Decision
from scout.sdk import Capabilities
from scout.store import Connection, apply_migrations, open_database
from scout.store.records import record_command, start_session
from scout.store.repositories import Store
from scout.suggest import NEXT, REST, Suggestions

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"
KEY = "e" * 64
OPENED = ("files", "open_file")


@pytest.fixture
def store(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    return opened


class Clicks:
    """The one method of the pipeline an offer may use."""

    def __init__(self) -> None:
        self.ran: list[tuple[str, str, dict[str, Any]]] = []

    async def panel_action(self, plugin: str, tool: str, arguments: Any, **_: Any) -> None:
        self.ran.append((plugin, tool, dict(arguments)))


class Desk:
    def __init__(self, store: Connection) -> None:
        self.store = store
        self.guard = Guard()
        self.host = PluginHost(self.guard, Capabilities())
        self.host.load_all(PLUGINS)
        self.sent: list[Frame] = []
        self.wanted = True
        self.modes = ["study", "focus"]
        self.clicks = Clicks()
        self.session = start_session(store, channel="voice")
        self.offers = self.a_maker()

    def a_maker(self, seconds: float = 15.0, clock: Callable[[], Any] | None = None) -> Suggestions:
        options = {} if clock is None else {"clock": clock}
        return Suggestions(
            self.store,
            host=self.host,
            guard=self.guard,
            send=self._keep,
            wanted=lambda: self.wanted,
            modes=lambda: self.modes,
            seconds=seconds,
            **options,
        )

    async def _keep(self, frame: Frame) -> None:
        self.sent.append(frame)

    async def ran(
        self, tool: tuple[str, str] = OPENED, *, route: str = "rule", status: str = "ok"
    ) -> UUID | None:
        """A command that has just ended. Returns the offer it led to."""
        before = len(self.sent)
        command = uuid4()
        record_command(
            self.store,
            command_id=str(command),
            session_id=self.session,
            transcript="open the medical report",
            route=route,
            intent=None,
            status=status,
        )
        await self.offers.after(
            Outcomes(command_id=command, transcript="", route=route, status=status, total_ms=1),
            Decision(route=cast("Any", route), plugin=tool[0], tool=tool[1]),
        )
        new = self.sent[before:]
        if not new:
            return None
        (frame,) = new
        assert isinstance(frame, m.SuggestionOffered)
        return frame.payload.suggestion_id

    async def answer(self, offer: UUID, *, accepted: bool) -> None:
        await self.offers.answer(offer, accepted=accepted, pipeline=cast("Pipeline", self.clicks))

    def rows(self) -> list[bool | None]:
        return [row.accepted for row in Store(self.store).suggestions.all()]


@pytest.fixture
def desk(store: Connection) -> Desk:
    return Desk(store)


def test_everything_in_the_table_exists_and_asks_nothing(desk: Desk) -> None:
    """§6: nothing above T1 is ever offered."""
    for (plugin, tool), following in NEXT.items():
        assert desk.host.plugins[plugin].manifest.tool(tool) is not None
        declared = desk.host.plugins[following.plugin].manifest.tool(following.tool)
        assert declared is not None
        assert declared.tier <= Tier.REVERSIBLE
        call = desk.host.tool_call(following.plugin, following.tool, dict(following.arguments))
        assert desk.host._guard.check(call).confirmation is Confirmation.NONE, "a click is enough"


async def test_ac1_one_offer_after_a_command_in_the_table(desk: Desk) -> None:
    assert await desk.ran() is not None
    assert desk.rows() == [None], "ignored until somebody says otherwise"


async def test_most_commands_lead_to_nothing(desk: Desk) -> None:
    assert await desk.ran(("system", "set_volume")) is None


@pytest.mark.parametrize("status", ["failed", "cancelled", "refused"])
async def test_ac2_nothing_after_a_command_that_did_not_work(desk: Desk, status: str) -> None:
    assert await desk.ran(status=status) is None


@pytest.mark.parametrize("route", ["llm", "dictation", "panel"])
async def test_ac5_ac6_only_after_what_the_user_said_themselves(desk: Desk, route: str) -> None:
    assert await desk.ran(route=route) is None


async def test_ac3_silence_is_ignored_and_runs_nothing(desk: Desk) -> None:
    desk.offers = desk.a_maker(seconds=0.01)
    offer = await desk.ran()
    assert offer is not None
    await asyncio.sleep(0.05)

    await desk.answer(offer, accepted=True)

    assert desk.clicks.ran == []
    assert desk.rows() == [None]


async def test_ac4_yes_runs_it_as_a_click(desk: Desk) -> None:
    offer = await desk.ran()
    assert offer is not None
    await desk.answer(offer, accepted=True)
    await desk.answer(offer, accepted=True)

    assert desk.clicks.ran == [("modes", "start_mode", {"name": "focus"})], "once"
    assert desk.rows() == [True]


async def test_no_is_written_down_and_runs_nothing(desk: Desk) -> None:
    offer = await desk.ran()
    assert offer is not None
    await desk.answer(offer, accepted=False)
    assert (desk.clicks.ran, desk.rows()) == ([], [False])


async def test_an_offer_nobody_made_runs_nothing(desk: Desk) -> None:
    await desk.ran()
    await desk.answer(uuid4(), accepted=True)
    assert (desk.clicks.ran, desk.rows()) == ([], [None])


async def test_doing_something_else_takes_the_offer_away(desk: Desk) -> None:
    offer = await desk.ran()
    assert offer is not None
    desk.offers.drop()
    await desk.answer(offer, accepted=True)
    assert desk.clicks.ran == []


async def test_ac8_switched_off_offers_nothing_and_writes_nothing(desk: Desk) -> None:
    desk.wanted = False
    assert await desk.ran() is None
    assert desk.rows() == []


async def test_there_is_a_rest_between_two_even_after_a_restart(desk: Desk) -> None:
    await desk.ran()
    desk.offers = desk.a_maker()
    assert await desk.ran() is None

    made = Store(desk.store).suggestions.all()[0].created_at
    desk.offers = desk.a_maker(clock=lambda: made + REST + timedelta(seconds=1))
    assert await desk.ran() is not None


async def test_nothing_is_offered_that_could_not_be_done(desk: Desk) -> None:
    desk.modes = ["study"]
    assert await desk.ran() is None, "the user deleted the mode"

    desk.modes = ["focus"]
    desk.guard.restrict("focus", frozenset({"system.set_volume"}))
    assert await desk.ran() is None, "the mode that is on does not allow it"

    desk.guard.restrict(None, None)
    desk.host.unload("modes")
    assert await desk.ran() is None, "the plugin is turned off"


async def test_the_offer_and_the_log_say_nothing_about_what_was_opened(desk: Desk) -> None:
    with capture_logs() as logged:
        offer = await desk.ran()
        assert offer is not None
        await desk.answer(offer, accepted=True)

    assert {"suggestion.offered", "suggestion.answered"} <= {line["event"] for line in logged}
    offers = [frame for frame in desk.sent if isinstance(frame, m.SuggestionOffered)]
    assert "medical" not in repr(offers) + repr(logged)
    assert offers[0].payload.text not in repr(logged)
