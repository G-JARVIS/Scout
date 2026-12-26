"""Excessive agency (LLM06) and unbounded consumption (LLM10).

Two rows of §3 with one shape: the agent does not stop.

> The agent keeps acting beyond the request -- allowed tools per mode, 8-step
> limit, no shell tool, no actions without a user request.

> A loop burns the free API quota -- daily token budget, rate limits, request
> size limits.

Each limit is a constant somewhere, and a constant is not a control until
something enforces it. These tests drive the real loop with a provider that
never stops asking for tools, and a budget that is already spent, and check
that Scout stops anyway. The numbers come from
`03-command-pipeline.md` stage 9, and are asserted against the spec's own
wording in `tests/unit/test_brain_loop.py`.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import httpx
import pytest

from scout.brain import (
    MAX_FAILURES,
    MAX_STEPS,
    MAX_TOOL_CALLS,
    AgentLoop,
    Budget,
    BudgetExceededError,
    Chunk,
    ChunkKind,
    Conversation,
    Ending,
    Message,
    ProviderError,
    Role,
    ToolRequest,
    Turn,
    Usage,
)
from scout.brain.provider import (
    MAX_REQUESTS_PER_MINUTE,
    TooManyRequestsError,
    collect,
    reply_lines,
)
from scout.guard import Guard
from scout.ipc.messages import MAX_FRAME_BYTES
from scout.plugins import PluginHost, read_manifest
from scout.sdk import Capabilities
from scout.sdk.context import TaskLine
from scout.sdk.context import Tasks as ScoutTasks
from scout.sdk.schema import MAX_STRING, MAX_WORDS, ValidationError, validate_arguments

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"


class Relentless:
    """A model that asks for the same tool for as long as it is allowed to."""

    name = "relentless"
    accepts_images = False

    def __init__(self) -> None:
        self.calls = 0

    async def stream(self, conversation: Conversation, tools: Any = ()) -> AsyncIterator[Chunk]:
        self.calls += 1
        yield Chunk(
            kind=ChunkKind.TOOL_REQUEST,
            tool_request=ToolRequest(
                id=f"r{self.calls}", tool="tasks.list_tasks", arguments={"status": "open"}
            ),
        )
        yield Chunk(kind=ChunkKind.DONE, usage=Usage(prompt_tokens=10, reply_tokens=10))


class Tasks:
    """Enough of the `tasks` scope to answer `list_tasks` forever.

    Only the two members `list_tasks` reaches: a double that implemented the
    whole protocol would be a second implementation to keep in step, and the
    cast says which part of it is being stood in for.
    """

    zone = "Asia/Kolkata"

    def now(self) -> datetime:
        return datetime(2026, 12, 26, tzinfo=UTC)

    async def listed(self, status: str = "open") -> Sequence[TaskLine]:
        return []


@pytest.fixture
def host() -> PluginHost:
    loaded = PluginHost(Guard(), Capabilities(tasks=cast("ScoutTasks", Tasks())))
    loaded.load(PLUGINS / "tasks")
    return loaded


def _turn(request: str = "what is on today") -> Turn:
    conversation = Conversation()
    conversation.add(Message(role=Role.USER, text=request))
    return Turn(request=request, conversation=conversation)


# --- Excessive agency (LLM06) -----------------------------------------------


async def test_a_model_that_never_stops_is_stopped(host: PluginHost) -> None:
    provider = Relentless()
    loop = AgentLoop(provider, host, ())

    turn = await loop.run(_turn())

    assert turn.ending is Ending.OUT_OF_STEPS
    assert turn.steps == MAX_STEPS
    assert provider.calls <= MAX_STEPS + 1, "one stream per step, and no more"


async def test_the_limit_is_the_eight_the_pipeline_spec_names() -> None:
    assert MAX_STEPS == 8
    assert MAX_FAILURES == 2


class Flood:
    """A model that asks for everything at once, in one reply."""

    name = "flood"
    accepts_images = False

    def __init__(self, requests: int) -> None:
        self.requests = requests

    async def stream(self, conversation: Conversation, tools: Any = ()) -> AsyncIterator[Chunk]:
        for index in range(self.requests):
            yield Chunk(
                kind=ChunkKind.TOOL_REQUEST,
                tool_request=ToolRequest(id=f"r{index}", tool="tasks.list_tasks", arguments={}),
            )
        yield Chunk(kind=ChunkKind.DONE)


async def test_one_reply_cannot_ask_for_everything_at_once(host: PluginHost) -> None:
    """A step is one answer from the model, and an answer can hold any number of
    calls, so the calls are counted as well."""
    turn = await AgentLoop(Flood(500), host, ()).run(_turn())

    assert turn.ending is Ending.OUT_OF_STEPS
    assert len(turn.results) == MAX_TOOL_CALLS


async def test_as_many_calls_as_are_allowed_still_get_an_answer(host: PluginHost) -> None:
    class Once(Flood):
        asked = False

        async def stream(self, conversation: Conversation, tools: Any = ()) -> AsyncIterator[Chunk]:
            if self.asked:
                yield Chunk(kind=ChunkKind.TEXT, text="Here they are.")
                return
            self.asked = True
            async for chunk in super().stream(conversation, tools):
                yield chunk

    turn = await AgentLoop(Once(MAX_TOOL_CALLS), host, ()).run(_turn())

    assert turn.ending is Ending.ANSWERED
    assert turn.reply == "Here they are."


class Drip:
    """A model that is always about to say something more."""

    name = "drip"
    accepts_images = False

    async def stream(self, conversation: Conversation, tools: Any = ()) -> AsyncIterator[Chunk]:
        while True:
            await asyncio.sleep(0.01)
            yield Chunk(kind=ChunkKind.TEXT, text=".")


async def test_a_reply_that_never_ends_is_cut_off(
    host: PluginHost, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The provider's own timeout is for silence. This one is never silent."""
    monkeypatch.setattr("scout.brain.loop.REQUEST_SECONDS", 0.2)

    async with asyncio.timeout(5):
        turn = await AgentLoop(Drip(), host, ()).run(_turn())

    assert turn.ending is Ending.OUT_OF_TIME


async def test_a_reply_cannot_be_endless_in_size_either() -> None:
    async def huge() -> AsyncIterator[Chunk]:
        while True:
            yield Chunk(kind=ChunkKind.TEXT, text="x" * 100_000)

    with pytest.raises(ProviderError, match="longer than"):
        await collect(huge())


async def test_nor_can_a_line_that_never_ends() -> None:
    """Below the adapters, where a line is put together before it is read."""

    async def body() -> AsyncIterator[bytes]:
        while True:
            yield b"x" * 100_000

    with pytest.raises(ProviderError, match="longer than"):
        await anext(reply_lines(httpx.Response(200, content=body())))


async def test_a_reply_arrives_line_by_line_however_it_was_cut_up() -> None:
    async def body() -> AsyncIterator[bytes]:
        for piece in (b"data: o", b"ne\r\nda", b"ta: two\n\n", b"data: three"):
            yield piece

    lines = [line async for line in reply_lines(httpx.Response(200, content=body()))]

    assert lines == ["data: one", "data: two", "", "data: three"]


def test_no_shipped_plugin_offers_a_shell() -> None:
    """ "No shell tool" is a property of the set of tools, so it is read from
    the manifests rather than asserted about any one of them."""
    names = [
        f"{read_manifest(folder).id}.{tool.name}"
        for folder in sorted(PLUGINS.iterdir())
        if (folder / "plugin.toml").is_file()
        for tool in read_manifest(folder).tools
    ]

    forbidden = ("shell", "exec", "run_command", "powershell", "cmd", "script", "eval")

    assert not [name for name in names if any(word in name for word in forbidden)]


async def test_nothing_runs_without_a_request(host: PluginHost) -> None:
    """A turn exists because somebody said something. There is no API for
    starting one without a request, and an empty one does nothing."""
    provider = Relentless()
    loop = AgentLoop(provider, host, ())

    turn = await loop.run(_turn(""))

    assert turn.request == ""
    assert turn.ending is not None


# --- Unbounded consumption (LLM10) ------------------------------------------


def test_a_spent_budget_refuses_the_next_request() -> None:
    budget = Budget(limit=1000)
    budget.record(Usage(prompt_tokens=1000))

    with pytest.raises(BudgetExceededError):
        budget.check()


def test_there_is_always_a_budget() -> None:
    """A row that names no figure gets the ordinary one. There is no value that
    means "no limit", because the install nobody configured is the usual one."""
    assert Budget().limit > 0
    with pytest.raises(ValueError, match="above zero"):
        Budget(limit=0)


def test_a_minute_holds_only_so_many_requests() -> None:
    """A day's budget is no help against a loop that spends it in a minute."""
    now = [0.0]
    budget = Budget(clock=lambda: now[0])
    for _ in range(MAX_REQUESTS_PER_MINUTE):
        budget.check()

    with pytest.raises(TooManyRequestsError):
        budget.check()

    now[0] = 61.0
    budget.check()


def test_a_frame_cannot_be_unbounded() -> None:
    assert MAX_FRAME_BYTES == 1024 * 1024


def test_an_argument_cannot_be_unbounded() -> None:
    """The request-size limit where it actually bites: tool arguments.

    A model that puts a megabyte in a tool call is the cheap version of LLM10,
    and `maxLength` on every string parameter is what refuses it.
    """
    params = {"query": {"type": "string", "maxLength": 200}}

    with pytest.raises(ValidationError):
        validate_arguments(params, {"query": "x" * 201})


def test_the_caps_are_the_ones_the_sdk_documents() -> None:
    assert MAX_STRING == 2000
    assert MAX_WORDS == 12
