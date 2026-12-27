"""How long the core takes to start, and what it holds while it waits (T3.38).

`07-quality.md` §2 has the two budgets. This starts the core the way the shell does,
in a temporary profile with no key, and measures:

- **Start**: from starting the process to `hello.ok`, which is when a hotkey would
  work. Several times, and the middle one counts.
- **Memory**: what the core has set aside after it has been left alone for a while.
  Set aside, and not "in use": Windows moves an idle program out of memory, and then
  "in use" looks small on a computer that is short of it.

The speech libraries are most of the memory, and they are only loaded when there is a
model for them. So there are two memory budgets: with the models that are installed on
this computer, and without any, which is what CI can check.

A start here is not the first one after the computer was turned on, when nothing has
been read from the disk yet. That one is slower and cannot be repeated.

    uv run --project core python scripts/bench_start.py            # measure and print
    uv run --project core python scripts/bench_start.py --check    # fail when over budget
    uv run --project core python scripts/bench_start.py --exe dist/scout-core/scout-core.exe
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import psutil

from scout.config import app_paths
from smoke_core import Running, SmokeError, hello, running

START_SECONDS: Final = 6.0
MEMORY_MB: Final = 250.0
BARE_MEMORY_MB: Final = 90.0
"""Without any model."""

STARTS: Final = 5
IDLE_SECONDS: Final = 10.0
SPEECH: Final = "whisper-base"


@dataclass(frozen=True, slots=True)
class Measured:
    starts: tuple[float, ...]
    idle_mb: float
    models: bool = True
    """Whether the core had the speech models."""

    @property
    def memory_limit(self) -> float:
        return MEMORY_MB if self.models else BARE_MEMORY_MB

    @property
    def start(self) -> float:
        return statistics.median(self.starts)


def over(found: Measured, *, seconds: float = START_SECONDS) -> list[str]:
    """What is over its budget, one line each."""
    problems = []
    if found.start > seconds:
        problems.append(f"the start took {found.start:.1f} s, and the limit is {seconds:g} s")
    if found.idle_mb > found.memory_limit:
        problems.append(
            f"idle memory is {found.idle_mb:.0f} MB, and the limit is {found.memory_limit:.0f} MB"
        )
    return problems


def committed_mb(pid: int) -> float:
    """The memory a process and its children have set aside.

    With the children, because `python` in a virtual environment is a small program
    that starts the real one.
    """
    process = psutil.Process(pid)
    family = [process, *process.children(recursive=True)]
    return float(sum(each.memory_info().private for each in family)) / 1_000_000


def installed_models() -> Path | None:
    """This computer's models, when what transcribing needs is among them."""
    folder = app_paths().models_dir
    return folder if (folder / SPEECH).is_dir() else None


def measure(
    command: list[str],
    *,
    models: Path | None,
    starts: int = STARTS,
    idle: float = IDLE_SECONDS,
) -> Measured:
    """Start the core `starts` times, and leave the last one alone for `idle` seconds."""
    times = []
    held = 0.0
    for number in range(starts):
        began = time.perf_counter()
        with running(command, models=models) as core, core.shell() as shell:
            shell.send(hello(core.token))
            _wait_for_hello(shell.recv(timeout=30))
            times.append(time.perf_counter() - began)
            if number == starts - 1:
                held = _left_alone(core, idle)
    return Measured(starts=tuple(times), idle_mb=held, models=models is not None)


def _wait_for_hello(frame: str | bytes) -> None:
    kind = json.loads(frame)["type"]
    if kind != "hello.ok":
        raise SmokeError(f"the core answered {kind} instead of hello.ok")


def _left_alone(core: Running, seconds: float) -> float:
    time.sleep(seconds)
    return committed_mb(core.process.pid)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Measure the core's start and idle memory")
    parser.add_argument("--exe", type=Path, help="a built core, instead of the source")
    parser.add_argument("--check", action="store_true", help="fail when over a budget")
    parser.add_argument("--no-models", action="store_true", help="start it the way a new user does")
    parser.add_argument(
        "--start-limit",
        type=float,
        default=START_SECONDS,
        help="seconds allowed for a start on this computer, when it is not a laptop",
    )
    chosen = parser.parse_args(argv)
    command = [str(chosen.exe)] if chosen.exe else [sys.executable, "-m", "scout"]

    try:
        found = measure(command, models=None if chosen.no_models else installed_models())
    except SmokeError as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1
    each = ", ".join(f"{seconds:.1f}" for seconds in found.starts)
    print(f"start   {found.start:.1f} s (each: {each})")
    print(
        f"memory  {found.idle_mb:.0f} MB set aside after {IDLE_SECONDS:.0f} s idle, "
        f"{'with' if found.models else 'without'} the speech models"
    )

    problems = over(found, seconds=chosen.start_limit)
    for problem in problems:
        print(f"::error::{problem}" if chosen.check else f"over: {problem}", file=sys.stderr)
    return 1 if problems and chosen.check else 0


if __name__ == "__main__":
    raise SystemExit(main())
