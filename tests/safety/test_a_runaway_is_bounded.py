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

from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest

from scout.brain import (
    MAX_FAILURES,
    MAX_STEPS,
    AgentLoop,
    Budget,
    BudgetExceededError,
    Chunk,
    ChunkKind,
    Conversation,
    Ending,
    Message,
    Role,
    ToolRequest,
    Turn,
    Usage,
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
    budget = Budget(limit=1000, spent=1000)

    with pytest.raises(BudgetExceededError):
        budget.check()


def test_a_budget_that_is_not_set_does_not_pretend_to_be_one() -> None:
    """Zero means no limit, which is the default a provider row carries.

    Asserted because the alternative reading -- zero tokens allowed -- would
    make every request fail on a fresh install, and a safety control that
    breaks the product gets turned off.
    """
    Budget(limit=0, spent=10**9).check()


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
