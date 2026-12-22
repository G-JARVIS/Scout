"""Per-stage timing (T0.9).

`03-command-pipeline.md` §7 gives a budget per stage on the reference laptop
(Core i5, 8 GB RAM, no GPU). This module is the instrument that reads it: the
pipeline wraps each stage in `Timeline.measure`, and what comes out is a record
that can be compared with the budget, logged, and written to a benchmark file.

Timings are allowed at INFO (§7 of `04-security-privacy.md` lists them), which
is why this module logs durations and nothing else: no transcript, no
arguments, no text — a stage's name and how long it took.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final

from scout.log import get_logger

__all__ = [
    "BUDGETS",
    "Budget",
    "Stage",
    "Timeline",
]

log = get_logger(__name__)


class Stage(StrEnum):
    """The stages the budget names, in pipeline order."""

    TRIGGER = "trigger"
    TRANSCRIBE = "transcribe"
    ROUTE = "route"
    LLM_FIRST_TOKEN = "llm_first_token"  # noqa: S105 - a stage name, not a credential
    TOOL = "tool"
    FIRST_AUDIO = "first_audio"
    TOTAL_SIMPLE = "total_simple"
    TOTAL_COMPLEX = "total_complex"


@dataclass(frozen=True, slots=True)
class Budget:
    """What a stage is allowed to take, in milliseconds.

    ``floor`` exists because two of the spec's targets are ranges (transcription
    is 500 to 900 ms): a measurement far under the floor usually means the stage
    did not really run, which is worth noticing rather than celebrating.
    """

    stage: Stage
    ceiling_ms: float
    floor_ms: float = 0.0
    note: str = ""

    def exceeded_by(self, measured_ms: float) -> float:
        """How far over the ceiling a measurement is; zero when inside it."""
        return max(0.0, measured_ms - self.ceiling_ms)


#: The table in `03-command-pipeline.md` §7, as data.
BUDGETS: Final[dict[Stage, Budget]] = {
    Stage.TRIGGER: Budget(Stage.TRIGGER, 100, note="Hotkey or wake word detected"),
    Stage.TRANSCRIBE: Budget(
        Stage.TRANSCRIBE, 900, floor_ms=500, note="Transcription of a 5 s command"
    ),
    Stage.ROUTE: Budget(Stage.ROUTE, 20, note="Rule router, no AI call"),
    Stage.LLM_FIRST_TOKEN: Budget(
        Stage.LLM_FIRST_TOKEN, 800, floor_ms=300, note="First token from a fast cloud model"
    ),
    Stage.TOOL: Budget(Stage.TOOL, 300, note="Tool execution"),
    Stage.FIRST_AUDIO: Budget(Stage.FIRST_AUDIO, 300, note="First spoken audio"),
    Stage.TOTAL_SIMPLE: Budget(Stage.TOTAL_SIMPLE, 1200, note="Simple command, end to end"),
    Stage.TOTAL_COMPLEX: Budget(
        Stage.TOTAL_COMPLEX, 4000, note="Complex command, to first spoken word"
    ),
}


@dataclass(slots=True)
class Timeline:
    """One request's stage timings.

    Not thread-safe and not meant to be: a timeline belongs to one request on
    one event loop.
    """

    corr_id: str | None = None
    stages: dict[str, float] = field(default_factory=dict)

    @contextmanager
    def measure(self, stage: Stage | str) -> Iterator[None]:
        """Time a block and record it under ``stage``.

        A stage that raises is still recorded: how long a failure took is as
        interesting as how long a success took, and more so when the failure is
        a timeout.
        """
        name = str(stage)
        started = time.perf_counter_ns()
        try:
            yield
        finally:
            elapsed_ms = (time.perf_counter_ns() - started) / 1_000_000
            self.stages[name] = round(elapsed_ms, 3)
            log.debug("timing.stage", stage=name, duration_ms=self.stages[name])

    def record(self, stage: Stage | str, duration_ms: float) -> None:
        """Record a duration measured elsewhere, for example by the shell."""
        self.stages[str(stage)] = round(duration_ms, 3)

    @property
    def total_ms(self) -> float:
        """Every stage added together.

        Stages that nest inside another would be counted twice, so the pipeline
        records the end-to-end figure as its own stage rather than summing.
        """
        return round(sum(self.stages.values()), 3)

    def over_budget(self) -> dict[str, float]:
        """Stages that went past their ceiling, and by how much."""
        over: dict[str, float] = {}
        for name, measured in self.stages.items():
            budget = BUDGETS.get(Stage(name)) if name in set(Stage) else None
            if budget is None:
                continue
            excess = budget.exceeded_by(measured)
            if excess > 0:
                over[name] = round(excess, 3)
        return over

    def as_dict(self) -> dict[str, object]:
        """A plain record, ready for a benchmark file."""
        return {
            "corr_id": self.corr_id,
            "stages": dict(self.stages),
            "total_ms": self.total_ms,
            "over_budget": self.over_budget(),
        }
