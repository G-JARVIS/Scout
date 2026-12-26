"""Someone else in the room (`04-security-privacy.md` §3).

> A friend shouts a command -- each laptop has one owner; T2+ actions need an
> on-screen click; voice verification later.

A microphone cannot tell who is speaking, so what protects the worst actions is
that they cannot be answered by speaking at all. `Confirmation.CLICK_OR_TYPED`
says so for T3, and `_accepts_for` in the pipeline turns it into the panel's
two buttons -- but a panel's buttons are a drawing. The core is what has to
refuse a spoken yes to a T3 question, because the answer arrives as a frame and
a frame can say anything the sender likes.

T2.22 found that it did not: `call_confirmed` took the confirmation kind as a
label to record, and ran the call whatever the kind was. The shell showed
"click" and "typed", and a frame saying `kind: voice` ran a shutdown. The fix
is in `PluginHost.call_confirmed`, the one place every route passes through.

T2.52 added the second half: the same check at the boundary the frame arrives
at, so a spoken yes to a T3 question is dropped before any call is reached.
Both read `guard.accepts`, which is why the list lives in one place.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid4

import pytest

from scout.guard import Confirmation, Guard, Outcome, Tier, Verdict, accepts
from scout.ipc import messages as m
from scout.pipeline import Pending, Pipeline
from scout.plugins import PluginHost
from scout.sdk import Capabilities

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"


@pytest.fixture
def powered() -> list[str]:
    return []


@pytest.fixture
def host(powered: list[str]) -> PluginHost:
    class Power:
        async def shutdown(self, delay_seconds: int) -> None:
            powered.append("shutdown")

        async def restart(self, delay_seconds: int) -> None:
            powered.append("restart")

        async def lock(self) -> None:
            powered.append("lock")

    class Clipboard:
        async def read(self) -> str:
            return "nothing in particular"

        async def write(self, text: str) -> None:
            return None

    capabilities: dict[str, Any] = {"power": Power(), "clipboard": Clipboard()}
    loaded = PluginHost(Guard(), Capabilities(**capabilities))
    loaded.load(PLUGINS / "system")
    loaded.load(PLUGINS / "clipboard")
    return loaded


# --- What each tier accepts -------------------------------------------------


def test_a_destructive_action_does_not_accept_a_voice() -> None:
    assert accepts(Confirmation.CLICK_OR_TYPED) == ("click", "typed")


def test_a_sensitive_one_does() -> None:
    """T2 is the tier where speaking is enough: "yes" to a screenshot is a
    question the user can judge by hearing it."""
    assert accepts(Confirmation.VOICE_OR_CLICK) == ("voice", "click")


def test_nothing_is_accepted_where_nothing_was_asked() -> None:
    """T0, T1 and a refusal have no answer to give, so none is accepted.

    An empty tuple rather than a permissive default: `call_confirmed` rejects
    any kind that is not in this list, and a default of "anything" would make
    the check pass for exactly the calls that never asked.
    """
    assert accepts(Confirmation.NONE) == ()
    assert accepts(Confirmation.REFUSED) == ()


# --- What the core does with an answer --------------------------------------


async def test_a_shouted_yes_cannot_shut_the_laptop_down(
    host: PluginHost, powered: list[str]
) -> None:
    """The threat, as one test. A T3 verdict plus `kind="voice"` runs nothing."""
    verdict, result = await host.call("system", "shutdown", {})
    assert verdict.outcome is Outcome.NEEDS_CONFIRMATION
    assert verdict.tier is Tier.DESTRUCTIVE
    assert result is None

    answered = await host.call_confirmed(verdict, {}, kind="voice")

    assert not answered.succeeded
    assert powered == [], "nothing happened, whatever the frame said"


async def test_the_refusal_names_what_it_needs(host: PluginHost) -> None:
    verdict, _ = await host.call("system", "restart", {})

    answered = await host.call_confirmed(verdict, {}, kind="voice")

    assert "click" in answered.message


async def test_a_click_still_shuts_it_down(host: PluginHost, powered: list[str]) -> None:
    """The counterpart: the check cannot pass by refusing everything."""
    verdict, _ = await host.call("system", "shutdown", {})

    answered = await host.call_confirmed(verdict, {}, kind="click")

    assert answered.succeeded
    assert powered == ["shutdown"]


async def test_typed_words_work_too(host: PluginHost, powered: list[str]) -> None:
    verdict, _ = await host.call("system", "restart", {})

    answered = await host.call_confirmed(verdict, {}, kind="typed")

    assert answered.succeeded
    assert powered == ["restart"]


async def test_a_voice_confirms_a_sensitive_action(host: PluginHost) -> None:
    """T2 is unchanged: this is a narrowing of T3, not of confirmation itself."""
    verdict, _ = await host.call("clipboard", "read_clipboard", {})
    assert verdict.confirmation is Confirmation.VOICE_OR_CLICK

    answered = await host.call_confirmed(verdict, {}, kind="voice")

    assert answered.succeeded


async def test_an_invented_kind_is_not_a_confirmation(host: PluginHost, powered: list[str]) -> None:
    """A kind nobody defined is not a yes either.

    `ConfirmationKind` is a `Literal` at the IPC boundary, so this cannot
    arrive from the shell -- but `call_confirmed` is reached by the rule route,
    the brain route and the mode runner, and the check belongs where they all
    pass rather than at one door.
    """
    verdict, _ = await host.call("system", "shutdown", {})

    answered = await host.call_confirmed(verdict, {}, kind="nodded")

    assert not answered.succeeded
    assert powered == []


async def test_the_refused_answer_is_recorded_as_a_denial(host: PluginHost) -> None:
    """The log says the call did not run, not that it was never asked about.

    Without this the ledger in `conftest.py` would see nothing at all, and "the
    frame lied and we dropped it" would look the same as "no such call".
    """
    seen: list[tuple[str, str]] = []

    async def observed(
        verdict: Any, arguments: Any, result: Any, confirmation: str, action_id: UUID
    ) -> None:
        seen.append((verdict.tool, confirmation))

    host.observer = observed

    verdict, _ = await host.call("system", "shutdown", {})
    await host.call_confirmed(verdict, {}, kind="voice")

    assert ("shutdown", "denied") in seen


# The boundary, which is the other place the same frame is checked (T2.52)


async def test_the_pipeline_drops_a_spoken_yes_to_a_t3_question() -> None:
    """Before any call: the frame does not reach `call_confirmed` at all.

    Checked here as well as in the pipeline's own tests because this is the
    threat, not the plumbing -- somebody in the room saying "yes" while a
    shutdown is on screen.
    """
    verdict = Verdict(
        outcome=Outcome.NEEDS_CONFIRMATION,
        tier=Tier.DESTRUCTIVE,
        confirmation=Confirmation.CLICK_OR_TYPED,
        plugin="system",
        tool="shutdown",
        reason="shut the computer down",
    )
    answered: asyncio.Future[m.ConfirmationAnsweredPayload] = (
        asyncio.get_running_loop().create_future()
    )
    confirmation_id = uuid4()
    waiting = Pending(
        confirmation_id=confirmation_id, verdict=verdict, arguments={}, answered=answered
    )

    spoken = m.ConfirmationAnsweredPayload(
        confirmation_id=confirmation_id, granted=True, kind="voice", typed_text=None
    )
    clicked = m.ConfirmationAnsweredPayload(
        confirmation_id=confirmation_id, granted=True, kind="click", typed_text=None
    )

    pipeline = cast("Any", object.__new__(Pipeline))
    pipeline._pending = {confirmation_id: waiting}

    assert pipeline.answer_confirmation(spoken) is False
    assert not answered.done(), "nothing was delivered to the waiting call"
    # And the question is still open: a dropped frame must not cancel it, or
    # saying "yes" from across the room becomes a way to stop the owner's click.
    assert pipeline.answer_confirmation(clicked) is True
    assert answered.result().kind == "click"


async def test_a_spoken_no_is_still_a_no() -> None:
    """The refusal direction is always delivered. A "no" that was dropped for
    naming the wrong kind leaves a T3 action waiting out its timeout."""
    verdict = Verdict(
        outcome=Outcome.NEEDS_CONFIRMATION,
        tier=Tier.DESTRUCTIVE,
        confirmation=Confirmation.CLICK_OR_TYPED,
        plugin="system",
        tool="shutdown",
        reason="shut the computer down",
    )
    answered: asyncio.Future[m.ConfirmationAnsweredPayload] = (
        asyncio.get_running_loop().create_future()
    )
    confirmation_id = uuid4()
    pipeline = cast("Any", object.__new__(Pipeline))
    pipeline._pending = {
        confirmation_id: Pending(
            confirmation_id=confirmation_id, verdict=verdict, arguments={}, answered=answered
        )
    }

    refused = m.ConfirmationAnsweredPayload(
        confirmation_id=confirmation_id, granted=False, kind="voice", typed_text=None
    )

    assert pipeline.answer_confirmation(refused) is True
    assert answered.result().granted is False
