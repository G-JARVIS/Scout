"""The provider adapter interface (T1.17).

ADR 0003: the user brings their own key, and the core talks to a model through
one interface with several implementations. This is that interface, plus the
parts every implementation shares — the budget, the retries, and the rule that
a key is read at the moment of use and never kept.

What an adapter owns, from ADR 0003: "request building, native function-calling
translation, streaming for first-token latency, retries, timeouts, token
accounting against `daily_token_budget`, and failover to a configured fallback
provider." Failover is `FallbackProvider` at the bottom of this file; the rest
is each adapter's own.

**Streaming is the point, not a feature.** `03-command-pipeline.md` §7 gives the
first token 300 to 800 ms and the first spoken audio 300 ms after that. A
provider that returns a finished reply cannot meet it, so `stream` is the
primary method and anything that wants the whole answer waits for the stream to
end.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final, Protocol, runtime_checkable

import httpx

from scout.brain.messages import Conversation, ToolRequest, ToolSchema
from scout.log import get_logger

__all__ = [
    "Budget",
    "BudgetExceededError",
    "Chunk",
    "ChunkKind",
    "FallbackProvider",
    "Provider",
    "ProviderError",
    "Reply",
    "Usage",
    "collect",
    "reply_lines",
]

log = get_logger(__name__)

REQUEST_TIMEOUT: Final = 30.0
"""Seconds for a whole reply.

`03-command-pipeline.md` §7 allows 60 s for a request end to end, and a request
is more than one model call: the loop can take eight steps. Half the budget for
one call leaves room for the rest to matter.
"""

FIRST_TOKEN_TIMEOUT: Final = 10.0
"""Seconds to wait for the first token before giving up on a provider.

Well beyond the 800 ms budget, because this is the number that decides when to
fail over rather than the number anybody is aiming at.
"""


MAX_REPLY_CHARS: Final = 2_000_000
"""How much of one reply Scout will read before giving up on it.

Far beyond any answer worth having: it is there for an endpoint that never stops
sending, which a timeout between two pieces never notices (LLM10).
"""


class ChunkKind(StrEnum):
    TEXT = "text"
    TOOL_REQUEST = "tool_request"
    DONE = "done"


@dataclass(frozen=True, slots=True)
class Chunk:
    """One piece of a streamed reply."""

    kind: ChunkKind
    text: str = ""
    tool_request: ToolRequest | None = None
    usage: Usage | None = None


@dataclass(frozen=True, slots=True)
class Usage:
    """What one call cost, for `daily_token_budget`."""

    prompt_tokens: int = 0
    reply_tokens: int = 0

    @property
    def total(self) -> int:
        return self.prompt_tokens + self.reply_tokens


@dataclass(frozen=True, slots=True)
class Reply:
    """A whole reply, once the stream has ended."""

    text: str = ""
    tool_requests: tuple[ToolRequest, ...] = ()
    usage: Usage = field(default_factory=Usage)

    @property
    def wants_tools(self) -> bool:
        return bool(self.tool_requests)


class ProviderError(Exception):
    """A provider could not answer.

    Args:
        retryable: Whether trying again, or trying another provider, might
            work. A missing key is not retryable; a rate limit is.
    """

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class BudgetExceededError(ProviderError):
    """`providers.daily_token_budget` is spent.

    `04-security-privacy.md` §3 lists unbounded consumption as a threat, and a
    free tier that is exhausted at ten in the morning is the version of it that
    actually happens.
    """

    def __init__(self, spent: int, budget: int) -> None:
        super().__init__(f"today's token budget is spent ({spent} of {budget})", retryable=False)


@dataclass(slots=True)
class Budget:
    """Tokens spent today, against what the provider row allows."""

    limit: int = 0
    """0 means no limit."""

    spent: int = 0

    def check(self) -> None:
        if self.limit and self.spent >= self.limit:
            raise BudgetExceededError(self.spent, self.limit)

    def record(self, usage: Usage) -> None:
        self.spent += usage.total


@runtime_checkable
class Provider(Protocol):
    """What the agent loop may assume about a model."""

    @property
    def name(self) -> str:
        """For the UI and the log: "the active provider is visible"."""
        ...

    @property
    def accepts_images(self) -> bool:
        """Whether this provider can be given a picture (T2.29).

        Declared by the adapter rather than guessed from the model name: a
        wrong guess here means either a screenshot that is sent and rejected
        with a provider error the user cannot act on, or a screenshot Scout
        refuses to send to a model that would have read it. The disclosure
        step reads this before it offers to send an image at all, so a
        provider with no image channel never asks the user a question whose
        yes it could not honour.
        """
        ...

    def stream(
        self, conversation: Conversation, tools: tuple[ToolSchema, ...] = ()
    ) -> AsyncIterator[Chunk]:
        """Stream one reply."""
        ...


async def collect(stream: AsyncIterator[Chunk]) -> Reply:
    """Drain a stream into a whole reply.

    For the agent loop, which needs the tool requests before it can act, and
    for tests. Anything user-facing should read the stream as it arrives.
    """
    text: list[str] = []
    requests: list[ToolRequest] = []
    usage = Usage()
    size = 0
    async for chunk in stream:
        size += len(chunk.text)
        if chunk.tool_request is not None:
            size += len(chunk.tool_request.tool) + len(str(chunk.tool_request.arguments))
        if size > MAX_REPLY_CHARS:
            raise _too_long()
        if chunk.kind is ChunkKind.TEXT:
            text.append(chunk.text)
        elif chunk.kind is ChunkKind.TOOL_REQUEST and chunk.tool_request is not None:
            requests.append(chunk.tool_request)
        elif chunk.kind is ChunkKind.DONE and chunk.usage is not None:
            usage = chunk.usage
    return Reply(text="".join(text), tool_requests=tuple(requests), usage=usage)


async def reply_lines(response: httpx.Response) -> AsyncIterator[str]:
    """A streamed response's lines, up to `MAX_REPLY_CHARS` of them.

    In place of `aiter_lines`, which waits for the end of a line however long
    that takes: a reply that is one endless line would be held in memory until
    there was none left.
    """
    size = 0
    pending = ""
    async for piece in response.aiter_text():
        size += len(piece)
        if size > MAX_REPLY_CHARS:
            raise _too_long()
        *lines, pending = (pending + piece).split("\n")
        for line in lines:
            yield line.removesuffix("\r")
    if pending:
        yield pending


def _too_long() -> ProviderError:
    return ProviderError("the model's reply was longer than Scout will read", retryable=False)


class FallbackProvider:
    """One provider, with another behind it.

    ADR 0003 asks for "failover to a configured fallback provider". The rule is
    the same as the speech-to-text one (T1.6): fail over on something that
    might work elsewhere, never on something that will fail the same way twice.
    A missing key is not a reason to try the other provider — it is a reason to
    tell the user to add a key.

    Failover happens only **before the first chunk**. Once text has reached the
    user, switching providers mid-reply would produce two half-answers stitched
    together, and the honest thing is to let the failure be visible.
    """

    def __init__(self, primary: Provider, standby: Provider) -> None:
        self._primary = primary
        self._standby = standby

    @property
    def name(self) -> str:
        return self._primary.name

    @property
    def accepts_images(self) -> bool:
        """Only if both can read one.

        The standby answers a call the primary could not, so a picture this
        pair accepts has to be one either of them can be given -- otherwise a
        failover turns a confirmed disclosure into a provider error.
        """
        return self._primary.accepts_images and self._standby.accepts_images

    async def stream(
        self, conversation: Conversation, tools: tuple[ToolSchema, ...] = ()
    ) -> AsyncIterator[Chunk]:
        started = False
        failure: ProviderError | None = None
        try:
            async for chunk in self._primary.stream(conversation, tools):
                started = True
                yield chunk
        except ProviderError as error:
            if started or not error.retryable:
                raise
            failure = error

        if failure is None:
            return

        log.info(
            "brain.failed_over",
            from_provider=self._primary.name,
            to_provider=self._standby.name,
            reason=str(failure),
        )

        async for chunk in self._standby.stream(conversation, tools):
            yield chunk
