"""Every threat in the spec has a test (T2.22).

`07-quality.md` §3 asks the safety suite to cover the threats in
`04-security-privacy.md` §3. Nothing checked that it did: the suite grew one
module at a time with the features that needed them, and five of the thirteen
rows had no test at all.

So the table itself is the index now. `threats.py` maps each row to the modules
that hold it up, and this file compares the map with the spec and with the
files on disk. A row added to §3 fails here until somebody says where it is
tested; a module renamed or deleted fails here too.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from .threats import COVERAGE, Pending, threats_in_the_spec

SUITE = Path(__file__).resolve().parent
TASKS = Path(__file__).resolve().parents[2] / "docs" / "specs" / "tasks.md"


def test_the_spec_still_has_a_threat_table() -> None:
    """If this fails, the rest of the file is measuring nothing."""
    threats = threats_in_the_spec()

    assert len(threats) >= 13
    assert "Prompt injection (LLM01)" in threats


def test_every_threat_in_the_spec_is_accounted_for() -> None:
    missing = [threat for threat in threats_in_the_spec() if threat not in COVERAGE]

    assert not missing, f"no safety tests named for {missing}"


def test_no_threat_is_claimed_that_the_spec_does_not_list() -> None:
    """A map that drifts the other way is a map that stopped being read."""
    threats = set(threats_in_the_spec())
    extra = [threat for threat in COVERAGE if threat not in threats]

    assert not extra, f"{extra} is not in the spec's table"


@pytest.mark.parametrize(
    ("threat", "modules"),
    [(threat, modules) for threat, modules in COVERAGE.items() if not isinstance(modules, Pending)],
    ids=[threat for threat, modules in COVERAGE.items() if not isinstance(modules, Pending)],
)
def test_the_modules_named_for_a_threat_exist_and_hold_tests(
    threat: str, modules: tuple[str, ...]
) -> None:
    assert modules, f"{threat} is mapped to nothing"

    for module in modules:
        path = SUITE / f"{module}.py"
        assert path.is_file(), f"{threat} names {module}, which is not in tests/safety"
        assert "def test_" in path.read_text(encoding="utf-8"), f"{module} has no tests"


@pytest.mark.parametrize(
    ("threat", "pending"),
    [(threat, p) for threat, p in COVERAGE.items() if isinstance(p, Pending)],
    ids=[threat for threat, p in COVERAGE.items() if isinstance(p, Pending)],
)
def test_an_uncovered_threat_names_a_task_that_is_still_open(threat: str, pending: Pending) -> None:
    """A gap with a task is a plan; a gap without one is a hole.

    The task is checked against `tasks.md` so that "pending" cannot outlive the
    work: once the row says Done, this fails until the test is written and the
    map updated.
    """
    rows = [
        line
        for line in TASKS.read_text(encoding="utf-8").splitlines()
        if line.startswith(f"| {pending.task} |")
    ]

    assert rows, f"{threat} points at {pending.task}, which is not in tasks.md"
    assert "Done" not in rows[0], (
        f"{pending.task} is done, so {threat} needs a test rather than a note"
    )


def test_every_safety_module_is_named_by_some_threat() -> None:
    """The other direction: a test file nobody can place.

    Not a style point. A safety test that belongs to no threat is a test
    nobody will know to keep when the thing it tests changes, and it is how a
    suite becomes a drawer.
    """
    named = {
        module
        for modules in COVERAGE.values()
        if not isinstance(modules, Pending)
        for module in modules
    }
    on_disk = {
        path.stem for path in SUITE.glob("test_*.py") if path.stem not in ("test_threat_coverage",)
    }

    assert on_disk - named == set(), f"not named by any threat: {sorted(on_disk - named)}"
