"""Tests for the latency harness (T1.31).

What is worth testing in a benchmark is not the numbers -- they differ per
machine, which is the point -- but whether the report tells the truth about
what it did and did not measure. A harness that silently omits a stage reads
as a pass.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from scout.timing import BUDGETS, Stage

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import bench_latency


def test_every_budget_stage_is_either_measured_or_explained() -> None:
    """The guarantee the whole file rests on: a report covers the budget table,
    and anything it cannot measure says why."""
    available, missing = bench_latency.model_stages()
    accounted = (
        set(bench_latency.HARNESS)
        | set(available)
        | {stage.value for stage in {**bench_latency.PENDING_STAGES, **missing}}
    )

    for stage in BUDGETS:
        assert stage.value in accounted, f"{stage.value} is in the budget table but not the report"


def test_a_pending_stage_says_why_rather_than_which_task() -> None:
    """A task number tells a reader when it might be measured; a reason tells
    them whether this report can be trusted for that stage."""
    for reason in bench_latency.PENDING_STAGES.values():
        assert not reason.startswith("T1."), reason
        assert len(reason) > 20, f"{reason!r} does not explain anything"


def test_a_stage_over_its_budget_is_reported() -> None:
    report = bench_latency.build_report(
        {Stage.ROUTE.value: {"runs": 5, "median_ms": 50.0, "p95_ms": 60.0, "max_ms": 61.0}}, 5
    )

    over = bench_latency.over_budget(report)

    assert over[Stage.ROUTE.value] == pytest.approx(30.0), "20 ms ceiling, 50 ms measured"


def test_a_stage_inside_its_budget_is_not_reported() -> None:
    report = bench_latency.build_report(
        {Stage.ROUTE.value: {"runs": 5, "median_ms": 2.0, "p95_ms": 3.0, "max_ms": 4.0}}, 5
    )

    assert bench_latency.over_budget(report) == {}


def test_plumbing_stages_are_not_compared_with_a_budget() -> None:
    """`ipc_validation` is not a stage of the pipeline, and inventing a budget
    for it would make the check fail for a reason the spec never set."""
    report = bench_latency.build_report(
        {"ipc_validation": {"runs": 5, "median_ms": 9000.0, "p95_ms": 9000.0, "max_ms": 9000.0}}, 5
    )

    assert bench_latency.over_budget(report) == {}


def test_the_report_says_it_is_not_the_reference_laptop() -> None:
    """`03-command-pipeline.md` §7 states its targets for one machine, and no
    figure from a developer's desktop stands in for it."""
    report = bench_latency.build_report({}, 1)

    assert report["machine"]["is_reference_laptop"] is False


def test_the_report_carries_the_budgets_it_was_checked_against() -> None:
    """A report without them cannot be read a year later, when the numbers in
    the spec have moved."""
    report = bench_latency.build_report({}, 1)

    assert set(report["budgets"]) == {stage.value for stage in BUDGETS}
