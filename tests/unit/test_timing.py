"""Tests for stage timing and the benchmark harness (T0.9)."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest

import bench_latency
import scout.timing
from bench_latency import (
    HARNESS,
    PENDING_STAGES,
    build_report,
    model_stages,
    over_budget,
    run,
    summarise,
)
from scout.timing import BUDGETS, Budget, Stage, Timeline

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def test_a_measured_block_is_recorded() -> None:
    timeline = Timeline()

    with timeline.measure(Stage.ROUTE):
        time.sleep(0.01)

    assert timeline.stages["route"] >= 9


def test_a_failing_stage_is_still_recorded() -> None:
    """How long a failure took matters as much as how long a success took."""
    timeline = Timeline()

    with pytest.raises(RuntimeError), timeline.measure(Stage.TOOL):
        raise RuntimeError("the tool blew up")

    assert "tool" in timeline.stages


def test_stages_add_up() -> None:
    timeline = Timeline()
    timeline.record(Stage.ROUTE, 12.0)
    timeline.record(Stage.TOOL, 30.0)

    assert timeline.total_ms == 42.0


def test_a_stage_over_its_ceiling_is_reported() -> None:
    timeline = Timeline()
    timeline.record(Stage.ROUTE, 50.0)  # ceiling is 20ms

    assert timeline.over_budget() == {"route": 30.0}


def test_a_stage_inside_its_ceiling_is_not_reported() -> None:
    timeline = Timeline()
    timeline.record(Stage.ROUTE, 5.0)
    timeline.record(Stage.TOTAL_SIMPLE, 1100.0)

    assert timeline.over_budget() == {}


def test_a_stage_with_no_budget_is_ignored() -> None:
    """The harness measures plumbing that the budget table does not name."""
    timeline = Timeline()
    timeline.record("bus_round_trip", 9999.0)

    assert timeline.over_budget() == {}


def test_the_record_is_ready_for_a_benchmark_file() -> None:
    timeline = Timeline(corr_id="abc")
    timeline.record(Stage.ROUTE, 5.0)

    record = timeline.as_dict()
    elapsed = record.pop("elapsed_ms")

    assert record == {
        "corr_id": "abc",
        "stages": {"route": 5.0},
        "total_ms": 5.0,
        "over_budget": {},
    }
    assert isinstance(elapsed, float), "the wall clock the turn is measured by (T2.36)"


def test_the_budget_table_matches_the_pipeline_spec() -> None:
    """Every stage in the spec's table, with the spec's numbers.

    `confirm` is the one stage with no budget and is meant to have none: it
    measures how long the user took to answer, which is not Scout being slow
    (T2.36).
    """
    assert set(BUDGETS) == set(Stage) - {Stage.CONFIRM}
    assert BUDGETS[Stage.TRIGGER].ceiling_ms == 100
    assert BUDGETS[Stage.TRANSCRIBE].floor_ms == 500
    assert BUDGETS[Stage.TRANSCRIBE].ceiling_ms == 900
    assert BUDGETS[Stage.ROUTE].ceiling_ms == 20
    assert BUDGETS[Stage.LLM_FIRST_TOKEN].ceiling_ms == 800
    assert BUDGETS[Stage.TOOL].ceiling_ms == 300
    assert BUDGETS[Stage.FIRST_AUDIO].ceiling_ms == 300
    assert BUDGETS[Stage.TOTAL_SIMPLE].ceiling_ms == 1200
    assert BUDGETS[Stage.TOTAL_COMPLEX].ceiling_ms == 4000


def test_a_budget_reports_how_far_over_a_measurement_is() -> None:
    budget = Budget(Stage.ROUTE, ceiling_ms=20)

    assert budget.exceeded_by(25) == 5
    assert budget.exceeded_by(20) == 0
    assert budget.exceeded_by(1) == 0


def test_timing_logs_carry_no_content(monkeypatch: pytest.MonkeyPatch) -> None:
    """Section 7 allows timings; it does not allow what was being timed.

    The module's logger is replaced rather than captured: structlog caches a
    bound logger on first use, so a level set by another test would otherwise
    decide whether this one sees anything.
    """
    recorded: list[tuple[str, dict[str, object]]] = []

    class Recorder:
        def debug(self, event: str, **keys: object) -> None:
            recorded.append((event, keys))

    monkeypatch.setattr(scout.timing, "log", Recorder())
    timeline = Timeline()

    with timeline.measure(Stage.TRANSCRIBE):
        pass

    assert recorded, "a measured stage logs its duration"
    for event, keys in recorded:
        assert event == "timing.stage"
        assert set(keys) == {"stage", "duration_ms"}
        assert keys["stage"] == "transcribe"


# The harness


def test_the_harness_measures_every_stage_it_declares() -> None:
    summary = summarise(asyncio.run(run(2)))

    assert set(summary) == set(HARNESS)
    assert all(figures["runs"] == 2 for figures in summary.values())

    report = build_report(summary, iterations=2)
    assert report["core_version"]
    assert report["machine"]["is_reference_laptop"] is False
    assert set(report["budgets"]) == {stage.value for stage in Stage if stage is not Stage.CONFIRM}
    assert over_budget(report) == {}


def test_the_harness_explains_every_stage_it_does_not_measure() -> None:
    """A report says what it does not cover, rather than covering less quietly.

    Phase 0 asserted that every stage was pending and that each named the task
    that would fill it in. Both changed with T1.31: the router and
    transcription are measured now, and what a reader needs about the rest is
    the reason it is absent -- a task number says when it might be measured,
    not whether this report can be trusted for that stage.
    """
    available, missing = model_stages()
    accounted = (
        set(HARNESS) | set(available) | {stage.value for stage in {**PENDING_STAGES, **missing}}
    )

    assert accounted >= {stage.value for stage in Stage}
    assert all(len(reason) > 20 for reason in PENDING_STAGES.values())


def test_a_report_is_written_where_releases_can_be_compared(tmp_path: Path) -> None:
    bench_latency.REPORTS = tmp_path
    assert bench_latency.main(["--iterations", "1", "--write", "--name", "test"]) == 0

    written = json.loads((tmp_path / "test.json").read_text(encoding="utf-8"))
    assert written["iterations"] == 1
    assert "bus_round_trip" in written["measured"]
