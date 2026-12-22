"""The latency benchmark harness (T0.9).

Runs every stage that exists today, records per-stage timings, and writes a
report under ``benchmarks/``. The pipeline stages from
`03-command-pipeline.md` §7 — transcription, the router, the model, speech — do
not exist yet (Phase 1), so the harness reports them as pending rather than
inventing a number for them. What it measures now is the plumbing those stages
will sit on: the event bus, the encrypted store, IPC validation.

Two things the spec leaves open, decided here and marked as decisions:

- **Where results live.** ``benchmarks/<name>.json``, committed, so a release
  can be compared with the one before it without a server.
- **What counts as a regression.** A stage over its budget ceiling fails
  ``--check``. Comparing with the previous run needs a baseline on the
  reference laptop, which does not exist yet — the machine is a human task
  (T0.8/T0.9) and no number measured on a developer's desktop should stand in
  for it.

Usage:
    python scripts/bench_latency.py                  # measure and print
    python scripts/bench_latency.py --write          # also write the report
    python scripts/bench_latency.py --check          # non-zero if over budget
    python scripts/bench_latency.py --iterations 50
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import platform
import statistics
import sys
import tempfile
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from scout import __version__
from scout.bus import EventBus, TriggerEvent
from scout.ipc import parse_frame
from scout.log import configure_logging
from scout.store import apply_migrations, open_database
from scout.timing import BUDGETS, Stage, Timeline

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
REPORTS = REPOSITORY_ROOT / "benchmarks"

# A key for a throwaway database. Not a secret: it opens nothing but the file
# this script creates in a temporary directory and deletes on the way out.
BENCH_KEY = "b" * 64

#: Stages the pipeline will fill in, listed so a report says what is missing
#: rather than quietly covering less than the budget table.
PENDING_STAGES: dict[Stage, str] = {
    Stage.TRIGGER: "T1.1 hotkey, T1.2 wake word",
    Stage.TRANSCRIBE: "T1.4 transcription",
    Stage.ROUTE: "T1.9 rule router",
    Stage.LLM_FIRST_TOKEN: "T1.12 provider client",
    Stage.TOOL: "T1.17 tool execution",
    Stage.FIRST_AUDIO: "T1.6 speech output",
    Stage.TOTAL_SIMPLE: "T1.24 the pipeline end to end",
    Stage.TOTAL_COMPLEX: "T1.24 the pipeline end to end",
}


async def _bus_round_trip() -> None:
    """One event from publish to a subscriber's return."""
    delivered = asyncio.Event()

    async def subscriber(_event: object) -> None:
        delivered.set()

    async with EventBus() as bus:
        bus.subscribe(TriggerEvent, subscriber)
        await bus.publish(TriggerEvent(type="trigger", source="hotkey"))
        await delivered.wait()


async def _store_open_and_migrate() -> None:
    """Opening the encrypted database and bringing the schema up to date."""
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "bench.db"
        connection = open_database(path, BENCH_KEY)
        try:
            apply_migrations(connection, path)
        finally:
            connection.close()


async def _ipc_validation() -> None:
    """Validating one frame, which happens on every message in both directions."""
    frame = json.dumps(
        {
            "protocol": "1.0",
            "id": str(uuid4()),
            "ts": "2026-12-21T09:14:03.002Z",
            "type": "command.submit",
            "corr_id": None,
            "payload": {"text": "volume 30", "session_id": None},
        }
    )
    parse_frame(frame)


#: What can be measured today. Each entry is its own stage name, kept distinct
#: from the budget table's stages so nothing here is mistaken for a pipeline
#: measurement.
HARNESS: dict[str, Callable[[], Awaitable[None]]] = {
    "bus_round_trip": _bus_round_trip,
    "store_open_and_migrate": _store_open_and_migrate,
    "ipc_validation": _ipc_validation,
}


async def run(iterations: int) -> dict[str, list[float]]:
    """Measure every harness stage ``iterations`` times."""
    samples: dict[str, list[float]] = {name: [] for name in HARNESS}

    for _ in range(iterations):
        for name, stage in HARNESS.items():
            timeline = Timeline()
            with timeline.measure(name):
                await stage()
            samples[name].append(timeline.stages[name])

    return samples


def summarise(samples: dict[str, list[float]]) -> dict[str, dict[str, float]]:
    """Median, p95 and worst case per stage.

    The median is what the spec's targets are stated against; p95 is what a
    user actually notices on a bad run.
    """
    summary: dict[str, dict[str, float]] = {}
    for name, values in samples.items():
        ordered = sorted(values)
        index = max(0, round(0.95 * len(ordered)) - 1)
        summary[name] = {
            "runs": len(ordered),
            "median_ms": round(statistics.median(ordered), 3),
            "p95_ms": round(ordered[index], 3),
            "max_ms": round(ordered[-1], 3),
        }
    return summary


def build_report(summary: dict[str, dict[str, float]], iterations: int) -> dict[str, Any]:
    return {
        "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "core_version": __version__,
        "iterations": iterations,
        "machine": {
            "python": platform.python_version(),
            "processor": platform.processor() or "unknown",
            "release": platform.platform(terse=True),
            # True only when a report is taken on the reference laptop
            # (Core i5, 8 GB, no GPU). Set by hand; nothing can detect it.
            "is_reference_laptop": False,
        },
        "measured": summary,
        "budgets": {
            stage.value: {
                "ceiling_ms": budget.ceiling_ms,
                "floor_ms": budget.floor_ms,
                "note": budget.note,
            }
            for stage, budget in BUDGETS.items()
        },
        "pending": {stage.value: task for stage, task in PENDING_STAGES.items()},
    }


def _display(path: Path) -> str:
    """A path relative to the repository when it is inside it, else as given."""
    try:
        return str(path.relative_to(REPOSITORY_ROOT))
    except ValueError:
        return str(path)


def print_table(report: dict[str, Any]) -> None:
    print(f"core {report['core_version']}, {report['iterations']} iterations")
    print(f"{'stage':<26}{'median':>10}{'p95':>10}{'max':>10}")
    for name, figures in report["measured"].items():
        print(
            f"{name:<26}{figures['median_ms']:>9.2f}ms"
            f"{figures['p95_ms']:>9.2f}ms{figures['max_ms']:>9.2f}ms"
        )
    print(f"\npipeline stages still to come: {len(report['pending'])}")
    for stage, task in report["pending"].items():
        print(f"  {stage:<22}{task}")


def over_budget(report: dict[str, Any]) -> dict[str, float]:
    """Harness stages that exceed a budget of the same name."""
    over: dict[str, float] = {}
    for name, figures in report["measured"].items():
        budget = BUDGETS.get(Stage(name)) if name in set(Stage) else None
        if budget is not None:
            excess = budget.exceeded_by(float(figures["median_ms"]))
            if excess > 0:
                over[name] = excess
    return over


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Record per-stage latency.")
    parser.add_argument("--iterations", type=int, default=20, help="Runs per stage (default 20).")
    parser.add_argument("--write", action="store_true", help="Write the report to benchmarks/.")
    parser.add_argument("--check", action="store_true", help="Exit non-zero if a stage is over.")
    parser.add_argument("--name", default="latest", help="Report file name without .json.")
    arguments = parser.parse_args(argv)

    if arguments.iterations < 1:
        parser.error("--iterations must be at least 1")

    # The harness measures; it does not narrate. Anything the stages log would
    # also be work the stages are timed on.
    configure_logging(logging.WARNING, force=True)

    report = build_report(summarise(asyncio.run(run(arguments.iterations))), arguments.iterations)
    print_table(report)

    if arguments.write:
        REPORTS.mkdir(parents=True, exist_ok=True)
        destination = REPORTS / f"{arguments.name}.json"
        destination.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"\nwrote {_display(destination)}")

    if arguments.check:
        exceeded = over_budget(report)
        if exceeded:
            for stage, excess in exceeded.items():
                print(f"{stage} is {excess:.2f}ms over its budget", file=sys.stderr)
            return 1
        print("\nevery measured stage is inside its budget")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
