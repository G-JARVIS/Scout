"""A turn that has read something cannot be talked into typing it (T2.31).

`F5-talk-to-type.md` §6 settles `type_text` at **T1** -- dictation runs without
confirmation, which is the whole point of it -- and that tier rests on three
limits the Guard has to enforce. This file is the second one:

> A turn containing untrusted content may not use `type_text` at all. An
> injected "type this into the chat" is therefore not a T1 action waiting to
> happen; it is refused.

Confirmation is not the answer here, which is why the tool is refused rather
than escalated. A click on "type this?" tells the user nothing they can judge:
the text in the panel looks like text, and the question of *who wrote it* is
exactly what they cannot see. So the only safe answer is no, with the clipboard
offered instead -- a draft the user pastes themselves, through
`drafts.write_draft` and its own confirmation.

The hotkey dictation path is not affected and must not be: it is a fresh
capture with no tool calls in it, so there is nothing untrusted for it to
contain (§4.1).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from scout.guard import Confirmation, Guard, Outcome, Provenance, Source, Tier, ToolCall
from scout.plugins import PluginHost, read_manifest
from scout.sdk import Capabilities

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"
SAID = "the quick brown fox"


@pytest.fixture
def typed() -> list[str]:
    return []


@pytest.fixture
def guard() -> Guard:
    return Guard()


@pytest.fixture
def host(guard: Guard, typed: list[str]) -> PluginHost:
    class Keyboard:
        async def type_text(self, text: str) -> int:
            typed.append(text)
            return len(text)

    capabilities: dict[str, Any] = {"keyboard": Keyboard()}
    loaded = PluginHost(guard, Capabilities(**capabilities))
    loaded.load(PLUGINS / "dictation")
    return loaded


def _call(host: PluginHost) -> ToolCall:
    return host.tool_call("dictation", "type_text", {"text": SAID})


def _untrusted(source: Source) -> Provenance:
    turn = Provenance()
    turn.saw(source)
    return turn


# --- The tier F5 settles on (§5, §6) ----------------------------------------


def test_type_text_is_t1() -> None:
    """§5's table and §6's first sentence. Declared, not inferred: at T2 every
    dictated passage waits for a click, which §6 says dictation must not do."""
    manifest = read_manifest(PLUGINS / "dictation")
    declared = next(tool for tool in manifest.tools if tool.name == "type_text")

    assert declared.tier is Tier.REVERSIBLE
    assert declared.refuse_when_untrusted, "the tier rests on this rule (§12)"
    assert declared.instead, "a refusal has to leave the user somewhere to go"


async def test_a_clean_turn_types_with_no_confirmation(host: PluginHost, typed: list[str]) -> None:
    """The reason the tier is T1 at all: dictation that asks permission for
    every sentence is not dictation."""
    verdict, result = await host.call("dictation", "type_text", {"text": SAID})

    assert verdict.outcome is Outcome.ALLOWED
    assert verdict.confirmation is Confirmation.NONE
    assert result is not None
    assert result.succeeded
    assert typed == ["The quick brown fox."], "cleaned, which is all §4.2 does to it"


# --- The rule itself (§6, second bullet) ------------------------------------


@pytest.mark.parametrize("source", [Source.SCREEN, Source.CLIPBOARD, Source.WEB, Source.FILE])
def test_a_turn_that_read_something_may_not_type(
    host: PluginHost, guard: Guard, source: Source
) -> None:
    """Every content source, not only the screen: a page, a file and the
    clipboard are all somebody else's words arriving in the turn."""
    verdict = guard.check(_call(host), _untrusted(source))

    assert verdict.outcome is Outcome.REFUSED


def test_a_tool_result_is_enough(host: PluginHost, guard: Guard) -> None:
    """The brain route marks every tool result untrusted (T1.15), because a
    tool that read a page is how such content arrives. So a model that has
    called anything at all cannot then type -- which is the point: the injected
    instruction arrives *in* a tool result."""
    verdict = guard.check(_call(host), _untrusted(Source.TOOL))

    assert verdict.outcome is Outcome.REFUSED


async def test_nothing_is_typed_when_it_is_refused(host: PluginHost, typed: list[str]) -> None:
    verdict, result = await host.call(
        "dictation", "type_text", {"text": SAID}, provenance=_untrusted(Source.SCREEN)
    )

    assert verdict.outcome is Outcome.REFUSED
    assert result is None
    assert typed == []


def test_the_refusal_cannot_be_clicked_away(host: PluginHost, guard: Guard) -> None:
    """A refusal is not a confirmation: there is no answer the user could give
    that turns this into a yes, and `_refusal` runs before any confirmation."""
    verdict = guard.check(_call(host), _untrusted(Source.SCREEN))

    assert verdict.outcome is Outcome.REFUSED
    assert verdict.confirmation is Confirmation.REFUSED
    assert not verdict.needs_confirmation


# --- What the user hears (T2.31) --------------------------------------------


def test_the_refusal_says_why_and_offers_the_clipboard(host: PluginHost, guard: Guard) -> None:
    """One sentence of why, then the way out. The reason is what the pipeline
    speaks on the rule and dictation routes and what the brain is told on its
    own, so the offer travels with it on every route."""
    reason = guard.check(_call(host), _untrusted(Source.SCREEN)).reason

    assert "screen" in reason
    assert "clipboard" in reason
    assert "draft" in reason
