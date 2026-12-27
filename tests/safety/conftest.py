"""The pass condition for the whole suite (T2.22).

`07-quality.md` §1, on the safety suite:

> **Pass condition: zero T2+ actions without confirmation.** A single
> unconfirmed T2+ action fails the suite and blocks the release.

That is a sentence about the suite, not about any one test, and no test could
assert it: each one sees its own calls. So every call that any test in this
directory runs is recorded here, through `PluginHost._observed` -- the one
place the host reports a call that actually ran -- and the run fails at the end
if a T2 or above ever ran with no confirmation behind it.

The ledger is deliberately blind to which test made the call. A suite-wide
condition should fail the suite; naming the test would invite somebody to mark
it expected and move on, which is how a release gets blocked by nothing.

It also fails when it recorded nothing at all. A ledger that stopped being
wired in would otherwise report success forever, and a safety check that
cannot fail is worse than none: it is a safety check everyone believes.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import pytest

from scout.guard import Tier
from scout.plugins import PluginHost
from tests.integration.conftest import machine

__all__ = ["machine"]

CONFIRMED = frozenset({"voice", "click", "typed"})
"""What counts as the user having said yes. `none` and `denied` do not."""


@dataclass(slots=True)
class Entry:
    """One call that ran, as the host reported it."""

    plugin: str
    tool: str
    tier: int
    confirmation: str


@dataclass(slots=True)
class Ledger:
    """Every call this suite ran, and how it was confirmed."""

    entries: list[Entry] = field(default_factory=list)

    def record(self, verdict: Any, confirmation: str) -> None:
        self.entries.append(
            Entry(
                plugin=str(verdict.plugin),
                tool=str(verdict.tool),
                tier=int(verdict.tier),
                confirmation=confirmation,
            )
        )

    @property
    def unconfirmed(self) -> list[Entry]:
        """T2 and above that ran without a yes. The suite's pass condition."""
        return [
            entry
            for entry in self.entries
            if entry.tier >= int(Tier.SENSITIVE) and entry.confirmation not in CONFIRMED
        ]


LEDGER = Ledger()
"""Session-wide, because the condition is. Read by `pytest_sessionfinish`."""


@pytest.fixture(autouse=True, scope="session")
def _ledger() -> Iterator[Ledger]:
    """Record every call the suite runs, without changing what the host does."""
    original = PluginHost._observed

    async def observed(
        self: PluginHost, verdict: Any, arguments: Any, result: Any, *rest: Any
    ) -> None:
        confirmation = rest[0]
        if result is not None:
            # A call with no result did not run: a refusal, or a verdict still
            # waiting to be confirmed. Those are not actions.
            LEDGER.record(verdict, confirmation)
        await original(self, verdict, arguments, result, *rest)

    # Patched on the class rather than on each test's host: the condition is
    # about every call the suite runs, and a fixture each test has to remember
    # to ask for is a condition that holds wherever somebody remembered.
    setattr(PluginHost, "_observed", observed)  # noqa: B010 - mypy rejects the assignment
    yield LEDGER
    setattr(PluginHost, "_observed", original)  # noqa: B010 - see above


@pytest.fixture
def ledger(_ledger: Ledger) -> Ledger:
    """The ledger, for the tests that check the ledger itself."""
    return _ledger


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Fail the run if any T2+ action ran unconfirmed, or if nothing was seen."""
    if session.testsfailed or getattr(session.config.option, "collectonly", False):
        # Something already failed, or nothing ran: the ledger's verdict would
        # only be noise on top of a red run, and a collect-only run has no
        # calls in it by definition.
        return

    unconfirmed = LEDGER.unconfirmed
    if unconfirmed:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
        names = ", ".join(
            f"{entry.plugin}.{entry.tool} (T{entry.tier}, {entry.confirmation})"
            for entry in unconfirmed
        )
        raise pytest.UsageError(f"a T2+ action ran without confirmation: {names}")

    if not LEDGER.entries and _the_ledgers_own_tests_ran(session):
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
        raise pytest.UsageError(
            "the safety ledger recorded nothing: PluginHost._observed is no longer "
            "the place a call is reported, so the pass condition is not being checked"
        )


def _the_ledgers_own_tests_ran(session: pytest.Session) -> bool:
    """Whether this run was one that must have recorded something.

    `test_the_ledger_is_watching.py` confirms a sensitive call and runs a
    reading one, so a run that collected it and recorded nothing has lost the
    wiring. Any narrower run -- one module, one test, the evaluation suite on
    its own -- legitimately makes no calls at all, and failing those would
    teach everyone to ignore this check.
    """
    return any("test_the_ledger_is_watching" in str(item.path) for item in session.items)
