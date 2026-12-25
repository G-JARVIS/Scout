"""Tests for the agent loop (T1.18) and the clarifying question (T1.20).

`03-command-pipeline.md` stage 9's four limits are the acceptance criteria: 8
steps, 60 s, two failures, 10 s per tool. Each has a test that reaches it,
because a limit nobody has reached is a limit nobody has checked.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from scout.brain import (
    MAX_FAILURES,
    MAX_STEPS,
    REQUEST_SECONDS,
    TOOL_SECONDS,
    AgentLoop,
    Chunk,
    ChunkKind,
    Conversation,
    Ending,
    FallbackProvider,
    Message,
    ProviderError,
    Role,
    ToolRequest,
    ToolSchema,
    Turn,
    Usage,
)
from scout.guard import Guard
from scout.plugins import PluginHost
from scout.sdk import Capabilities

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"


class ScriptedProvider:
    """A provider that replies with whatever the test lined up."""

    def __init__(self, *replies: list[Chunk], name: str = "scripted") -> None:
        self._replies = list(replies)
        self._name = name
        self.calls = 0

    @property
    def name(self) -> str:
        return self._name

    async def stream(
        self, conversation: Conversation, tools: tuple[ToolSchema, ...] = ()
    ) -> AsyncIterator[Chunk]:
        self.calls += 1
        reply = self._replies.pop(0) if self._replies else [Chunk(kind=ChunkKind.TEXT, text="done")]
        for chunk in reply:
            yield chunk
        yield Chunk(kind=ChunkKind.DONE, usage=Usage(prompt_tokens=10, reply_tokens=2))


class BrokenProvider:
    def __init__(self, *, retryable: bool, name: str = "broken") -> None:
        self._retryable = retryable
        self._name = name

    @property
    def name(self) -> str:
        return self._name

    async def stream(
        self, conversation: Conversation, tools: tuple[ToolSchema, ...] = ()
    ) -> AsyncIterator[Chunk]:
        # The empty loop is what makes this an async generator; the raise then
        # happens when it is first iterated, which is where a real provider's
        # failure happens too.
        for _ in ():
            yield Chunk(kind=ChunkKind.DONE)
        raise ProviderError("nope", retryable=self._retryable)


class FakeApps:
    def __init__(self) -> None:
        self.launched: list[str] = []

    async def launch(self, name: str) -> str:
        if name.casefold() != "chrome":
            raise LookupError(name)
        self.launched.append(name)
        return "Google Chrome"


class SlowApps:
    async def launch(self, name: str) -> str:
        await asyncio.sleep(30)
        return name  # pragma: no cover - the loop gives up first


def says(text: str) -> list[Chunk]:
    return [Chunk(kind=ChunkKind.TEXT, text=text)]


def asks(tool: str, arguments: dict[str, Any], *, call_id: str = "call_1") -> list[Chunk]:
    return [
        Chunk(
            kind=ChunkKind.TOOL_REQUEST,
            tool_request=ToolRequest(id=call_id, tool=tool, arguments=arguments),
        )
    ]


def host_with(**kwargs: Any) -> PluginHost:
    host = PluginHost(Guard(), Capabilities(**kwargs))
    host.load_all(PLUGINS)
    return host


def turn_for(request: str = "open chrome") -> Turn:
    conversation = Conversation()
    conversation.add(Message(role=Role.USER, text=request))
    return Turn(request=request, conversation=conversation)


# A plain turn


async def test_a_reply_with_no_tool_call_ends_the_turn() -> None:
    loop = AgentLoop(ScriptedProvider(says("It is half past four.")), host_with())

    turn = await loop.run(turn_for("what time is it"))

    assert turn.ending is Ending.ANSWERED
    assert turn.reply == "It is half past four."
    assert turn.steps == 1


async def test_a_tool_call_runs_and_the_model_gets_the_result() -> None:
    apps = FakeApps()
    loop = AgentLoop(
        ScriptedProvider(asks("apps.open_app", {"name": "chrome"}), says("Opening Chrome.")),
        host_with(apps=apps),
    )

    turn = await loop.run(turn_for())

    assert turn.ending is Ending.ANSWERED
    assert apps.launched == ["chrome"]
    tool_messages = [m for m in turn.conversation.messages if m.role is Role.TOOL]
    assert tool_messages[0].text == "Opening Google Chrome"
    assert tool_messages[0].tool_call_id == "call_1"


# Stage 9's limits


async def test_the_loop_stops_after_eight_steps() -> None:
    """A model that keeps asking for tools forever."""
    apps = FakeApps()
    provider = ScriptedProvider(*[asks("apps.open_app", {"name": "chrome"}) for _ in range(20)])
    loop = AgentLoop(provider, host_with(apps=apps))

    turn = await loop.run(turn_for())

    assert turn.ending is Ending.OUT_OF_STEPS
    assert turn.steps == MAX_STEPS


async def test_the_loop_stops_after_sixty_seconds() -> None:
    """Proved with an injected clock rather than by waiting a minute."""
    ticks = iter([0.0, 0.0, REQUEST_SECONDS + 1])
    loop = AgentLoop(
        ScriptedProvider(asks("apps.open_app", {"name": "chrome"}), says("hello")),
        host_with(apps=FakeApps()),
        clock=lambda: next(ticks),
    )

    turn = await loop.run(turn_for())

    assert turn.ending is Ending.OUT_OF_TIME


async def test_the_loop_stops_after_two_failures() -> None:
    provider = ScriptedProvider(*[asks("apps.open_app", {"name": "nothing"}) for _ in range(6)])
    loop = AgentLoop(provider, host_with(apps=FakeApps()))

    turn = await loop.run(turn_for())

    assert turn.ending is Ending.TOO_MANY_FAILURES
    assert turn.failures == MAX_FAILURES


async def test_a_tool_that_hangs_is_given_up_on() -> None:
    """Stage 8's 10 s. The tool may still be running; the loop must not wait."""
    loop = AgentLoop(
        ScriptedProvider(
            asks("apps.open_app", {"name": "chrome"}),
            says("That did not work."),
        ),
        host_with(apps=SlowApps()),
    )

    async def run() -> Turn:
        return await loop.run(turn_for())

    turn = await asyncio.wait_for(run(), timeout=TOOL_SECONDS + 5)

    assert turn.failures >= 1
    timeouts = [m for m in turn.conversation.messages if "took too long" in m.text]
    assert timeouts, "the model should be told the tool timed out"


# What the loop will not do


async def test_a_tool_from_a_plugin_that_is_not_loaded_is_not_called() -> None:
    """There is no shell tool, and a model asking for one gets told so rather
    than having the name resolved against anything."""
    loop = AgentLoop(
        ScriptedProvider(asks("shell.run", {"command": "del /s C:\\"}), says("I cannot do that.")),
        host_with(),
    )

    turn = await loop.run(turn_for("delete everything"))

    tool_messages = [m for m in turn.conversation.messages if m.role is Role.TOOL]
    assert tool_messages, "the model should be told, in the conversation"
    assert "shell is not loaded" in tool_messages[0].text
    assert turn.failures == 1


async def test_a_bare_tool_name_is_not_called() -> None:
    """Every real tool is `plugin.tool`; a bare name matches nothing, and
    guessing which plugin was meant is how the wrong tool runs."""
    loop = AgentLoop(
        ScriptedProvider(asks("run", {"command": "whatever"}), says("I cannot do that.")),
        host_with(),
    )

    turn = await loop.run(turn_for("run something"))

    refusals = [m for m in turn.conversation.messages if "not a tool you can call" in m.text]
    assert refusals
    assert turn.failures == 1


async def test_a_refused_call_is_reported_to_the_model_not_retried_silently() -> None:
    """The model is told, in the conversation, so it can say something sensible
    rather than trying the same thing again."""
    loop = AgentLoop(
        ScriptedProvider(
            asks("system.set_volume", {"percent": "loud"}),
            says("I could not set the volume."),
        ),
        host_with(),
    )

    turn = await loop.run(turn_for("make it loud"))

    tool_messages = [m for m in turn.conversation.messages if m.role is Role.TOOL]
    assert tool_messages
    assert "do not fit" in tool_messages[0].text


async def test_a_tool_result_marks_the_turn_untrusted() -> None:
    """T1.15: a tool that read a page or a file is how untrusted content
    arrives."""
    loop = AgentLoop(
        ScriptedProvider(asks("apps.open_app", {"name": "chrome"}), says("Done.")),
        host_with(apps=FakeApps()),
    )

    turn = await loop.run(turn_for())

    assert turn.provenance.untrusted
    assert "tool" in turn.provenance.untrusted_sources


# Confirmation (T1.20 and the Guard's T2/T3 flow)


async def test_a_t3_call_pauses_the_turn() -> None:
    loop = AgentLoop(
        ScriptedProvider(asks("system.shutdown", {"delay_seconds": 0})),
        host_with(),
    )

    turn = await loop.run(turn_for("shut down the computer"))

    assert turn.ending is Ending.NEEDS_CONFIRMATION
    assert not turn.finished, "the turn is paused, not over"
    assert turn.pending is not None


async def test_saying_no_ends_the_turn_without_going_back_to_the_model() -> None:
    """A model told "the user said no" will often propose the same thing
    another way, and the person has already answered that question."""
    provider = ScriptedProvider(asks("system.shutdown", {"delay_seconds": 0}))
    loop = AgentLoop(provider, host_with())
    turn = await loop.run(turn_for("shut down"))
    calls_before = provider.calls

    turn = await loop.confirm(turn, accepted=False)

    assert turn.ending is Ending.ANSWERED
    assert provider.calls == calls_before, "no further model call"
    assert turn.pending is None


async def test_confirming_runs_the_call() -> None:
    """`drafts.write_draft` is the T2 here; `type_text` was until T2.31 made it
    T1, which is the one tier that does not come back for an answer."""
    loop = AgentLoop(
        ScriptedProvider(asks("drafts.write_draft", {"text": "hello"})),
        host_with(clipboard=_FakeClipboard(), keyboard=_FakeKeyboard()),
    )
    turn = await loop.run(turn_for("draft hello"))

    turn = await loop.confirm(turn, accepted=True)

    assert turn.ending is Ending.ANSWERED
    assert turn.results[-1].succeeded


async def test_confirming_a_turn_that_asked_nothing_is_refused() -> None:
    loop = AgentLoop(ScriptedProvider(says("hello")), host_with())
    turn = await loop.run(turn_for("hello"))

    with pytest.raises(ValueError, match="not waiting for a confirmation"):
        await loop.confirm(turn, accepted=True)


# Provider failures and failover (ADR 0003)


async def test_a_provider_failure_ends_the_turn_with_what_went_wrong() -> None:
    loop = AgentLoop(BrokenProvider(retryable=False), host_with())

    turn = await loop.run(turn_for())

    assert turn.ending is Ending.PROVIDER_FAILED
    assert "nope" in turn.reply


async def test_failover_happens_on_a_retryable_failure() -> None:
    standby = ScriptedProvider(says("I am the standby."), name="standby")
    loop = AgentLoop(FallbackProvider(BrokenProvider(retryable=True), standby), host_with())

    turn = await loop.run(turn_for())

    assert turn.reply == "I am the standby."
    assert standby.calls == 1


async def test_failover_does_not_happen_on_a_missing_key() -> None:
    """It would fail the same way on the other provider; telling the user is
    the only thing that helps."""
    standby = ScriptedProvider(says("standby"), name="standby")
    loop = AgentLoop(FallbackProvider(BrokenProvider(retryable=False), standby), host_with())

    turn = await loop.run(turn_for())

    assert turn.ending is Ending.PROVIDER_FAILED
    assert standby.calls == 0


async def test_cancellation_ends_the_turn_quietly() -> None:
    """T1.32: Esc, or the spoken word "stop". The user changed their mind,
    which is not an error."""

    class Cancelling:
        name = "cancelling"

        async def stream(
            self, conversation: Conversation, tools: tuple[ToolSchema, ...] = ()
        ) -> AsyncIterator[Chunk]:
            for _ in ():
                yield Chunk(kind=ChunkKind.DONE)
            raise asyncio.CancelledError

    loop = AgentLoop(Cancelling(), host_with())

    turn = await loop.run(turn_for())

    assert turn.ending is Ending.CANCELLED


# What is written down


async def test_a_turn_logs_its_shape_and_not_its_content() -> None:
    """`04-security-privacy.md` §7."""
    loop = AgentLoop(ScriptedProvider(says("Your password is in the vault.")), host_with())

    turn = await loop.run(turn_for("where is my password"))

    fields = turn.as_log_fields()
    assert "password" not in str(fields)
    assert fields["ending"] == "answered"
    assert fields["steps"] == 1


async def test_tokens_add_up_across_steps() -> None:
    loop = AgentLoop(
        ScriptedProvider(asks("apps.open_app", {"name": "chrome"}), says("Done.")),
        host_with(apps=FakeApps()),
    )

    turn = await loop.run(turn_for())

    assert turn.usage.total == 24, "two calls at 12 tokens each"


def _async(value: Any) -> Any:
    async def run() -> Any:
        return value

    return run()


class _FakeKeyboard:
    def __init__(self) -> None:
        self.typed: list[str] = []

    async def type_text(self, text: str) -> None:
        self.typed.append(text)


class _FakeClipboard:
    def __init__(self) -> None:
        self.text = ""

    async def read(self) -> str:
        return self.text

    async def write(self, text: str) -> None:
        self.text = text
