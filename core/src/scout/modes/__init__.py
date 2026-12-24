"""Workspace modes (T2.3, F11).

One command opens the six things a piece of work needs. A mode is a row the
user wrote, not a script Scout invented: `scout.modes.steps` says what a step
may be and `scout.modes.runner` runs them, each through the Guard.
"""

from __future__ import annotations

from scout.modes.runner import (
    START_TOOL,
    ModeRun,
    ModeRunner,
    Sender,
    StepOutcome,
    rules_for,
    validate,
)
from scout.modes.steps import (
    MAX_STEPS,
    MAX_TIER,
    MAX_TIMER_MINUTES,
    ModeError,
    Step,
    TimerStep,
    ToolStep,
    parse_steps,
    tool_names,
)

__all__ = [
    "MAX_STEPS",
    "MAX_TIER",
    "MAX_TIMER_MINUTES",
    "START_TOOL",
    "ModeError",
    "ModeRun",
    "ModeRunner",
    "Sender",
    "Step",
    "StepOutcome",
    "TimerStep",
    "ToolStep",
    "parse_steps",
    "rules_for",
    "tool_names",
    "validate",
]
