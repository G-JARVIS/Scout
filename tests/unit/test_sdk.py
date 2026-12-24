"""Tests for the plugin SDK (T1.13).

The acceptance criterion is `02-architecture.md` §4's worked example: the
plugin written there must load and run as written.
"""

from __future__ import annotations

import pytest

from scout.sdk import (
    Capabilities,
    Context,
    Result,
    ResultError,
    ToolSpecError,
    context_for,
    tool,
    tools_in,
)


class FakeBrowser:
    def __init__(self) -> None:
        self.opened: list[str] = []

    async def open(self, url: str) -> None:
        self.opened.append(url)


class FakeAudio:
    def __init__(self, level: int = 20) -> None:
        self.level = level

    async def volume(self) -> int:
        return self.level

    async def set_volume(self, percent: int) -> None:
        self.level = percent


# The spec's own example


@tool("play")
async def play(ctx: Context, query: str) -> Result:
    """Search YouTube and play the top result."""
    await ctx.browser.open(f"https://www.youtube.com/results?search_query={query}")
    return Result.ok(f"Playing {query} on YouTube")


async def test_the_plugin_from_the_architecture_spec_runs() -> None:
    browser = FakeBrowser()
    ctx = context_for("youtube", ["browser.open"], Capabilities(browser=browser))

    result = await play(ctx, "lofi")

    assert result.succeeded
    assert result.message == "Playing lofi on YouTube"
    assert browser.opened == ["https://www.youtube.com/results?search_query=lofi"]


def test_the_decorator_records_the_tool() -> None:
    specs = tools_in(__import__(__name__, fromlist=["play"]))

    assert "play" in specs
    assert specs["play"].parameters == ("query",)
    assert specs["play"].doc == "Search YouTube and play the top result."


# An ungranted API is absent, not refused


async def test_an_ungranted_api_is_absent() -> None:
    """`02-architecture.md` §4, in those words. A plugin granted nothing has no
    object to call, not a disabled one."""
    ctx = context_for("youtube", [], Capabilities(browser=FakeBrowser()))

    with pytest.raises(AttributeError, match=r"not granted browser\.open"):
        _ = ctx.browser


async def test_a_granted_api_is_present() -> None:
    ctx = context_for("youtube", ["browser.open"], Capabilities(browser=FakeBrowser()))

    assert ctx.grants("browser.open")
    assert ctx.browser is not None


async def test_one_permission_does_not_bring_another() -> None:
    """The point of scopes: `apps.launch` is not a way to reach the clipboard."""
    ctx = context_for(
        "apps",
        ["apps.launch"],
        Capabilities(browser=FakeBrowser(), audio=FakeAudio()),
    )

    with pytest.raises(AttributeError, match=r"system\.audio"):
        _ = ctx.audio


async def test_the_error_names_the_permission_to_add() -> None:
    """A plugin author reading a traceback should not have to guess."""
    ctx = context_for("mine", [], Capabilities())

    with pytest.raises(AttributeError, match="mine has no audio API"):
        _ = ctx.audio


async def test_a_capability_the_core_does_not_have_is_still_absent() -> None:
    """Granted but unavailable — no audio device, say — is absent too, so a
    plugin cannot be handed a None and call a method on it."""
    ctx = context_for("mine", ["system.audio"], Capabilities(audio=None))

    with pytest.raises(AttributeError):
        _ = ctx.audio


def test_a_permission_with_a_target_is_kept() -> None:
    """`net:youtube.com` and `fs.read:Documents` are real permissions the Guard
    checks against a target. Dropping one here would turn a permission the user
    approved into one nobody enforces."""
    ctx = context_for("youtube", ["browser.open", "net:youtube.com"], Capabilities())

    assert ctx.grants("net:youtube.com")


# What the decorator refuses


def test_a_blocking_tool_is_refused() -> None:
    """Everything the core does with a tool is awaited, and a blocking tool
    would stall the loop that is also running capture."""

    def sync_tool(ctx: Context) -> Result:
        return Result.ok("done")

    with pytest.raises(ToolSpecError, match="must be an async function"):
        tool("sync")(sync_tool)  # type: ignore[arg-type]


def test_a_tool_without_ctx_is_refused() -> None:
    with pytest.raises(ToolSpecError, match="must take ctx"):

        @tool("no_ctx")
        async def no_ctx(query: str) -> Result:
            return Result.ok("done")


def test_a_tool_taking_anything_is_refused() -> None:
    """*args hides which arguments a tool takes, and the manifest check is the
    only thing between an invented parameter and the function."""
    with pytest.raises(ToolSpecError, match="may not take"):

        @tool("loose")
        async def loose(ctx: Context, *args: str) -> Result:
            return Result.ok("done")


def test_a_nameless_tool_is_refused() -> None:
    with pytest.raises(ToolSpecError, match="needs a name"):
        tool("  ")


# Results


def test_a_result_needs_something_to_say() -> None:
    """The message is what the user hears."""
    with pytest.raises(ResultError, match="needs a message"):
        Result.ok("   ")


def test_a_reversible_result_carries_the_old_value() -> None:
    result = Result.reversible("Volume set to 30", undo={"percent": 20})

    assert result.undoable
    assert result.undo == {"percent": 20}


def test_a_reversible_result_with_nothing_to_undo_is_refused() -> None:
    """Only the tool knows what the value was before it changed it. A tool that
    claims reversibility and returns nothing is a bug, not an undo."""
    with pytest.raises(ResultError, match="needs something to undo"):
        Result.reversible("Volume set", undo={})


def test_a_failure_has_nothing_to_undo() -> None:
    """An undo payload on a failure is how a half-finished action gets undone
    twice."""
    with pytest.raises(ResultError, match="nothing to undo"):
        Result(succeeded=False, message="no", undo={"percent": 20})


def test_a_failure_is_not_an_exception() -> None:
    """F6 §4.2: an unknown application produces a short reply naming what was
    not found."""
    result = Result.failed("I could not find an app called Chrom", code="not_found")

    assert not result.succeeded
    assert result.code == "not_found"


def test_a_result_logs_the_outcome_and_not_the_message() -> None:
    """`04-security-privacy.md` §7: a message can hold a file name or a search
    query."""
    result = Result.ok("Searching for my medical records", query="my medical records")

    fields = result.as_log_fields()

    assert fields == {"ok": True, "code": "", "undoable": False}
