"""The agent loop (T1.18) and the clarifying question (T1.20).

`03-command-pipeline.md` stage 9 gives four limits, and ADR 0006 explains why
they are in code rather than in a framework: **8 steps**, **60 s per request**,
**stop after two failures**, **10 s per tool**. Every one of them is a constant
below, with the section beside it.

What the loop may do is narrow by construction. It can ask the model, it can
ask the Guard to run a tool, and it can ask the user one question. It cannot
run anything itself — `04-security-privacy.md` §4, "LLM output is never
executed as code" — and the only way a tool runs is `PluginHost.call`, which
checks with the Guard first.

**The two-failure rule is counted per request, not per tool.** ADR 0004's open
questions note that the spec does not say which, and per request is the reading
that bounds the damage: a model that cannot get one tool to work will usually
try a different tool next, and three failures in a row is three times the
latency either way.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final

from scout.brain.messages import Conversation, Message, Role, ToolRequest, ToolSchema
from scout.brain.provider import Provider, ProviderError, Usage, collect
from scout.guard import Outcome, Provenance, Source, Verdict
from scout.log import get_logger
from scout.plugins.host import PluginHost, PluginLoadError
from scout.sdk import Result

__all__ = [
    "MAX_FAILURES",
    "MAX_STEPS",
    "REQUEST_SECONDS",
    "TOOL_SECONDS",
    "AgentLoop",
    "Ending",
    "Turn",
]

log = get_logger(__name__)

MAX_STEPS: Final = 8
"""`03-command-pipeline.md` stage 9: "8 steps"."""

REQUEST_SECONDS: Final = 60.0
"""`03-command-pipeline.md` stage 9: "60 s per request"."""

MAX_FAILURES: Final = 2
"""`03-command-pipeline.md` stage 9: "stop after two failures"."""

TOOL_SECONDS: Final = 10.0
"""`03-command-pipeline.md` stage 8: "the plugin runs with a 10 s timeout"."""


class Ending(StrEnum):
    """Why a turn stopped. Recorded on the `commands` row."""

    ANSWERED = "answered"
    """The model replied and asked for nothing more."""

    NEEDS_CONFIRMATION = "needs_confirmation"
    """A tool call is waiting for the user. The turn is paused, not over."""

    ASKED = "asked"
    """Scout asked its one clarifying question (F8, T1.20)."""

    OUT_OF_STEPS = "out_of_steps"
    OUT_OF_TIME = "out_of_time"
    TOO_MANY_FAILURES = "too_many_failures"
    PROVIDER_FAILED = "provider_failed"
    CANCELLED = "cancelled"


@dataclass(slots=True)
class Turn:
    """One request, from what was said to what Scout ended up saying."""

    request: str
    conversation: Conversation
    provenance: Provenance = field(default_factory=Provenance)
    steps: int = 0
    failures: int = 0
    usage: Usage = field(default_factory=Usage)
    reply: str = ""
    ending: Ending = Ending.ANSWERED
    pending: Verdict | None = None
    """A call waiting for the user's confirmation, with its arguments."""

    pending_arguments: dict[str, object] = field(default_factory=dict)
    results: list[Result] = field(default_factory=list)

    @property
    def finished(self) -> bool:
        return self.ending is not Ending.NEEDS_CONFIRMATION

    def as_log_fields(self) -> dict[str, object]:
        """INFO-safe: never the request, the reply or any argument."""
        return {
            "ending": str(self.ending),
            "steps": self.steps,
            "failures": self.failures,
            "tokens": self.usage.total,
            "untrusted_turn": self.provenance.untrusted,
        }


class AgentLoop:
    """Runs one request to its end, within the spec's limits.

    Args:
        provider: The model.
        host: The plugin host, which is the only way to a tool.
        tools: What the model may ask for, from the prompt builder's filter.
        clock: Injected for the tests that have to prove a 60 s limit without
            taking 60 s.
    """

    def __init__(
        self,
        provider: Provider,
        host: PluginHost,
        tools: tuple[ToolSchema, ...] = (),
        *,
        clock: object = time.monotonic,
    ) -> None:
        self._provider = provider
        self._host = host
        self._tools = tools
        self._clock = clock if callable(clock) else time.monotonic

    async def run(self, turn: Turn) -> Turn:
        """Take a turn as far as it goes."""
        started = self._clock()

        while True:
            exhausted = self._limit_reached(turn, started)
            if exhausted is not None:
                return self._stop(turn, exhausted, str(exhausted))

            turn.steps += 1
            try:
                reply = await collect(self._provider.stream(turn.conversation, self._tools))
            except ProviderError as error:
                turn.reply = str(error)
                return self._stop(turn, Ending.PROVIDER_FAILED, "the provider failed")
            except asyncio.CancelledError:
                # Esc, or "stop" (T1.32). Not an error: the user changed their
                # mind, and the turn ends where it is.
                return self._stop(turn, Ending.CANCELLED, "cancelled")

            turn.usage = Usage(
                prompt_tokens=turn.usage.prompt_tokens + reply.usage.prompt_tokens,
                reply_tokens=turn.usage.reply_tokens + reply.usage.reply_tokens,
            )
            turn.conversation.add(
                Message(
                    role=Role.ASSISTANT,
                    text=reply.text,
                    tool_requests=reply.tool_requests,
                )
            )

            if not reply.wants_tools:
                turn.reply = reply.text
                return self._stop(turn, Ending.ANSWERED, "answered")

            paused = await self._run_tools(turn, reply.tool_requests)
            if paused is not None:
                turn.reply = reply.text
                return paused

    def _limit_reached(self, turn: Turn, started: float) -> Ending | None:
        """Which of stage 9's limits, if any, this turn has reached."""
        if turn.steps >= MAX_STEPS:
            return Ending.OUT_OF_STEPS
        if self._clock() - started >= REQUEST_SECONDS:
            return Ending.OUT_OF_TIME
        if turn.failures >= MAX_FAILURES:
            return Ending.TOO_MANY_FAILURES
        return None

    async def _run_tools(self, turn: Turn, requests: tuple[ToolRequest, ...]) -> Turn | None:
        """Run what the model asked for. Returns a paused turn, or None."""
        for request in requests:
            if not request.plugin:
                self._answer(
                    turn,
                    request,
                    Result.failed(
                        f"{request.tool} is not a tool you can call", code="unknown_tool"
                    ),
                )
                turn.failures += 1
                continue

            try:
                verdict, result = await asyncio.wait_for(
                    self._host.call(
                        request.plugin,
                        request.bare_tool,
                        dict(request.arguments),
                        provenance=turn.provenance,
                    ),
                    timeout=TOOL_SECONDS,
                )
            except TimeoutError:
                # Stage 8's 10 s. The tool may still be running; what the loop
                # must not do is wait for it.
                self._answer(
                    turn, request, Result.failed(f"{request.tool} took too long", code="timeout")
                )
                turn.failures += 1
                continue
            except PluginLoadError as error:
                self._answer(turn, request, Result.failed(str(error), code="unknown_tool"))
                turn.failures += 1
                continue

            if verdict.needs_confirmation:
                turn.pending = verdict
                turn.pending_arguments = dict(request.arguments)
                return self._stop(turn, Ending.NEEDS_CONFIRMATION, "waiting for the user")

            if verdict.outcome is Outcome.REFUSED:
                # The model is told, in the conversation, so it can say
                # something sensible rather than silently trying again.
                self._answer(turn, request, Result.failed(verdict.reason, code="refused"))
                turn.failures += 1
                continue

            if result is None:  # pragma: no cover - allowed always returns a result
                continue

            turn.results.append(result)
            if not result.succeeded:
                turn.failures += 1
            # A tool result is untrusted content (T1.15): a tool that read a
            # page or a file is how such content arrives.
            turn.provenance.saw(Source.TOOL)
            self._answer(turn, request, result)
        return None

    def _answer(self, turn: Turn, request: ToolRequest, result: Result) -> None:
        turn.conversation.add(
            Message(
                role=Role.TOOL,
                text=result.message,
                tool_call_id=request.id,
                source=Source.TOOL,
            )
        )

    def _stop(self, turn: Turn, ending: Ending, why: str) -> Turn:
        turn.ending = ending
        log.info("brain.turn_ended", reason=why, **turn.as_log_fields())
        return turn

    async def confirm(self, turn: Turn, *, accepted: bool) -> Turn:
        """Carry on after the user answered a confirmation.

        A refusal ends the turn rather than going back to the model: a model
        told "the user said no" will often propose the same thing a different
        way, and the person has already answered that question.
        """
        if turn.pending is None:
            raise ValueError("this turn is not waiting for a confirmation")

        verdict = turn.pending
        turn.pending = None

        if not accepted:
            turn.reply = "All right, I will leave it."
            return self._stop(turn, Ending.ANSWERED, "the user said no")

        result = await self._host.call_confirmed(
            verdict, dict(turn.pending_arguments), provenance=turn.provenance
        )
        turn.results.append(result)
        if not result.succeeded:
            turn.failures += 1
        turn.reply = result.message
        return self._stop(turn, Ending.ANSWERED, "confirmed and done")
