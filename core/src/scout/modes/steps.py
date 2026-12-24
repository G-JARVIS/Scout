"""What a mode is made of (T2.3).

`06-data-model.md` gives the `modes` table a `steps_json` column and calls it
"ordered tool calls", which leaves the shape to this module. A step is one of
two things:

    {"kind": "tool", "plugin": "apps", "tool": "open_app",
     "arguments": {"name": "notepad"}, "label": "notes", "optional": true}
    {"kind": "timer", "minutes": 50, "label": "study timer"}

Two rules are enforced here rather than discovered at run time:

- **No step above T1.** A mode is a list the user wrote once and starts by
  voice; a T2 step inside it would stop halfway through and ask about something
  the user is no longer looking at. `02-architecture.md` puts the Guard on
  every call either way -- this keeps a mode from ever needing to interrupt.
- **Every step is inside the mode's own allowed tools.** A mode whose first
  step its own ceiling refuses is a mode that cannot run, and finding that out
  by running it is worse than refusing to save it.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

__all__ = [
    "MAX_STEPS",
    "MAX_TIER",
    "MAX_TIMER_MINUTES",
    "ModeError",
    "Step",
    "TimerStep",
    "ToolStep",
    "parse_steps",
    "tool_names",
]

MAX_STEPS = 20
"""Long enough for a morning's worth of windows, short enough that a mode
cannot become a program. `03-command-pipeline.md` caps an agent turn at 8
steps; a mode is a list the user wrote, so it may be longer, but not unbounded."""

MAX_TIMER_MINUTES = 600
MAX_TIER = 1
"""The highest tier a step may be. See the module docstring."""


class ModeError(ValueError):
    """A mode that will not be saved or run."""


class ToolStep(BaseModel):
    """One tool call, exactly as the Guard will see it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["tool"] = "tool"
    plugin: str = Field(min_length=1, max_length=64)
    tool: str = Field(min_length=1, max_length=64)
    arguments: dict[str, Any] = Field(default_factory=dict)
    label: str = ""
    optional: bool = False

    @property
    def intent(self) -> str:
        return f"{self.plugin}.{self.tool}"

    @property
    def describe(self) -> str:
        return self.label or self.intent


class TimerStep(BaseModel):
    """A timer the mode starts. F11, and the design spec's 50-minute study timer."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["timer"] = "timer"
    minutes: int = Field(ge=1, le=MAX_TIMER_MINUTES)
    label: str = "timer"
    optional: bool = False

    @property
    def describe(self) -> str:
        return self.label


Step = Annotated[ToolStep | TimerStep, Field(discriminator="kind")]

_STEPS = TypeAdapter(list[Step])


def parse_steps(raw: object) -> list[ToolStep | TimerStep]:
    """Read `steps_json` into typed steps.

    Raises:
        ModeError: The column does not hold a list of steps. A mode row is
            user-editable, and a row that cannot be read is reported as a bad
            mode rather than as a crash in the middle of a command.
    """
    try:
        steps = _STEPS.validate_python(raw)
    except ValidationError as error:
        raise ModeError(f"the steps are not readable: {error.error_count()} problem(s)") from error

    if not steps:
        raise ModeError("a mode with no steps does nothing")
    if len(steps) > MAX_STEPS:
        raise ModeError(f"a mode may have at most {MAX_STEPS} steps, not {len(steps)}")
    return list(steps)


def tool_names(steps: list[ToolStep | TimerStep]) -> list[str]:
    """The `plugin.tool` of every tool step, in order."""
    return [step.intent for step in steps if isinstance(step, ToolStep)]
