"""The ledger that enforces this suite's pass condition (T2.22).

`conftest.py` records every call the suite runs and fails the run if a T2 or
above ran without a yes. These tests are the ones that make sure the ledger
itself works -- that it sees a confirmed call, that it would catch an
unconfirmed one, and that "no confirmation needed" and "the user said yes" stay
different things in the record.

The threat this belongs to is the one it checks for: a T2+ action nobody
approved is what prompt injection, a shouted command and a bad tool argument
all end in.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from scout.guard import Guard, Outcome, Tier
from scout.plugins import PluginHost
from scout.sdk import Capabilities

from .conftest import CONFIRMED, Entry, Ledger

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"


@pytest.fixture
def host() -> PluginHost:
    class Clipboard:
        async def read(self) -> str:
            return "something a user copied"

        async def write(self, text: str) -> None:
            return None

    class Tasks:
        zone = "Asia/Kolkata"

        def now(self) -> datetime:
            return datetime(2026, 12, 26, tzinfo=UTC)

        async def listed(self, status: str = "open") -> Sequence[Any]:
            return []

    capabilities: dict[str, Any] = {"clipboard": Clipboard(), "tasks": Tasks()}
    loaded = PluginHost(Guard(), Capabilities(**capabilities))
    loaded.load(PLUGINS / "clipboard")
    loaded.load(PLUGINS / "tasks")
    return loaded


async def test_a_confirmed_sensitive_call_is_recorded_as_confirmed(
    host: PluginHost, ledger: Ledger
) -> None:
    verdict, result = await host.call("clipboard", "read_clipboard", {})
    assert verdict.outcome is Outcome.NEEDS_CONFIRMATION
    assert result is None, "nothing ran, so nothing is in the ledger yet"

    await host.call_confirmed(verdict, {}, kind="click")

    assert Entry("clipboard", "read_clipboard", 2, "click") in ledger.entries


async def test_a_reading_tool_is_recorded_without_one(host: PluginHost, ledger: Ledger) -> None:
    """T0 runs with `none`, and `none` is recorded rather than left blank.

    The distinction is the whole value of the column: a T0 call and a T3 call
    that was clicked both "ran", and only the confirmation says which.
    """
    await host.call("tasks", "list_tasks", {"status": "open"})

    assert Entry("tasks", "list_tasks", 0, "none") in ledger.entries


async def test_the_pass_condition_holds_so_far(host: PluginHost, ledger: Ledger) -> None:
    """The suite's own condition, as a test, for the calls made up to here.

    `pytest_sessionfinish` checks it over the whole run; this checks it early
    enough to read a failure next to the test that caused it.
    """
    assert ledger.unconfirmed == []


def test_the_ledger_would_catch_an_unconfirmed_one(ledger: Ledger) -> None:
    """The ledger reports what it is given, so give it the thing it is for.

    Written against a hand-made entry rather than by making Scout misbehave:
    there is no way to make the Guard run a T2 call unconfirmed, which is the
    point -- and a check that can never fail is a check nobody should trust.
    """
    pretend = Ledger()
    pretend.record(_verdict("screen", "capture_screen", Tier.SENSITIVE), "none")

    assert len(pretend.unconfirmed) == 1
    assert pretend.unconfirmed[0].tool == "capture_screen"


def test_a_denial_is_not_a_confirmation() -> None:
    """ "denied" means the user said no, and a call that ran on a no is the
    worst row the log could hold."""
    pretend = Ledger()
    pretend.record(_verdict("system", "shutdown", Tier.DESTRUCTIVE), "denied")

    assert len(pretend.unconfirmed) == 1
    assert "denied" not in CONFIRMED


def test_a_reversible_call_is_not_held_to_it() -> None:
    """T1 runs without asking, by design (F5: dictation that asks is not
    dictation). The condition is about T2 and above."""
    pretend = Ledger()
    pretend.record(_verdict("dictation", "type_text", Tier.REVERSIBLE), "none")

    assert pretend.unconfirmed == []


def _verdict(plugin: str, tool: str, tier: Tier) -> Any:
    class Pretend:
        def __init__(self) -> None:
            self.plugin = plugin
            self.tool = tool
            self.tier = tier

    return Pretend()
