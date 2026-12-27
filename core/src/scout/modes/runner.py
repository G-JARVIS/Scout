"""Starting a workspace mode (T2.3, F11).

A mode is a row the user wrote: trigger phrases in English and Hinglish,
ordered steps that call tools that already exist, an optional timer, and the
tools the Brain may use while it is active.

What this module owns:

- **Running the steps.** In order, each through `PluginHost.call`, so each one
  goes through the Guard. Nothing here calls a plugin's code.
- **What a failure means.** A step that fails is named. The run stops there
  unless the step is marked optional, which is the brief's rule and the
  opposite of carrying on regardless: a coding mode whose editor did not open
  should not go on to arrange windows around a window that is not there.
- **The ceiling.** `allowed_tools_json` is handed to the Guard when the mode
  starts and taken back when it stops. It can only take tools away.
- **The timer.** A `tasks` row with a `remind_at`, handed to the reminder
  scheduler -- the same one the user's own reminders go through (T2.16). It
  used to be an `asyncio.sleep` per mode, which meant a forty-minute timer was
  lost the moment the core restarted; now it is a row, so it is read back.

- **The end, when the user gave one** (T3.29). "Focus mode for an hour" ends the
  mode after the hour. The end is kept here and not in a row, because the mode is
  too: a core that restarts comes back with no mode on. The hour also replaces the
  mode's own timer, so there is one reminder, and it says the hour is up.

The trigger phrases become router rules here too, because the router is handed
rules and does not read the database.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Final, Protocol, runtime_checkable
from uuid import uuid4

from scout.guard import Guard, Outcome
from scout.ipc import Frame
from scout.ipc import messages as m
from scout.log import get_logger
from scout.modes.steps import ModeError, TimerStep, ToolStep, parse_steps, tool_names
from scout.plugins import PluginHost, PluginLoadError
from scout.router.rules import Rule, RuleError
from scout.sdk import Result
from scout.store.connection import Connection
from scout.store.models import Mode, Task
from scout.store.repositories import Store
from scout.when import DEFAULT_ZONE, spoken

__all__ = [
    "START_TOOL",
    "ModeRun",
    "ModeRunner",
    "Schedule",
    "Sender",
    "StepOutcome",
    "rules_for",
    "validate",
]


class Sender(Protocol):
    """How a frame reaches the shell. The pipeline's own sender fits."""

    async def __call__(self, frame: Frame) -> None: ...


@runtime_checkable
class Schedule(Protocol):
    """The part of the reminder scheduler a mode needs (T2.16).

    A protocol rather than the class, so that `modes` does not import the
    scheduler to start a timer: a mode's timer is a reminder, and this is all a
    reminder has to be able to do.
    """

    def schedule(self, task: Task) -> None: ...
    def cancel(self, task_id: str) -> None: ...


log = get_logger(__name__)

PLUGIN: Final = "modes"
START_TOOL: Final = "start_mode"
CHECK_SECONDS: Final = 30.0
"""How often the clock is read while a mode has an end. Read, and not slept
through, because a laptop that was closed for the hour has had its hour."""

START_TIER: Final = 1
"""`01-features.md` and the design spec's feature table: F11 is T1."""


@dataclass(frozen=True, slots=True)
class StepOutcome:
    """What one step did."""

    index: int
    label: str
    succeeded: bool
    detail: str
    optional: bool = False

    @property
    def number(self) -> int:
        """The step's place in the mode, counting from one, as a person says it."""
        return self.index + 1


@dataclass(slots=True)
class ModeRun:
    """What starting a mode did, step by step."""

    mode: str
    steps: list[StepOutcome] = field(default_factory=list)
    stopped_at: StepOutcome | None = None
    """The required step that failed, when one did. The run ended there."""

    @property
    def succeeded(self) -> bool:
        return self.stopped_at is None

    @property
    def done(self) -> int:
        return sum(1 for step in self.steps if step.succeeded)

    @property
    def message(self) -> str:
        """One line for the user, naming the step that failed when one did."""
        if self.stopped_at is not None:
            return (
                f"{self.mode} mode stopped at step {self.stopped_at.number}, "
                f"{self.stopped_at.label}: {self.stopped_at.detail}"
            )
        skipped = [step for step in self.steps if not step.succeeded]
        if skipped:
            names = ", ".join(step.label for step in skipped)
            return f"{self.mode} mode is on. {len(skipped)} optional step(s) did not run: {names}."
        return f"{self.mode} mode is on, all {self.done} steps."


def validate(mode: Mode, tiers: dict[str, int]) -> list[ToolStep | TimerStep]:
    """Check a mode against its steps, its ceiling and the loaded tools.

    Args:
        mode: The row.
        tiers: The tier of every loaded tool, by `plugin.tool`.

    Returns:
        The parsed steps.

    Raises:
        ModeError: A step names a tool nobody has loaded, a step is above T1,
            or a step is outside the mode's own allowed tools.
    """
    steps = parse_steps(mode.steps_json)

    unknown = [name for name in tool_names(steps) if name not in tiers]
    if unknown:
        raise ModeError(f"{mode.name} uses tools that are not loaded: {', '.join(unknown)}")

    too_risky = [name for name in tool_names(steps) if tiers[name] > 1]
    if too_risky:
        raise ModeError(
            f"{mode.name} has steps above T1, which a mode may not ask about: "
            f"{', '.join(too_risky)}"
        )

    if mode.allowed_tools_json is not None:
        allowed = set(mode.allowed_tools_json)
        outside = [name for name in tool_names(steps) if name not in allowed]
        if outside:
            raise ModeError(
                f"{mode.name} has steps its own allowed tools would refuse: {', '.join(outside)}"
            )
    return steps


def rules_for(modes: list[Mode]) -> list[Rule]:
    """Turn every mode's trigger phrases into router rules.

    The mode's name travels as a fixed argument rather than a slot: "padhai
    mode" starts the mode called study, and no amount of matching gets that out
    of the words.
    """
    rules: list[Rule] = []
    for mode in modes:
        for phrase in mode.trigger_phrases_json:
            try:
                rules.append(
                    Rule(
                        plugin=PLUGIN,
                        tool=START_TOOL,
                        phrase=phrase,
                        risk_tier=START_TIER,
                        params={"name": {"type": "string", "maxLength": 64}},
                        arguments={"name": mode.name},
                    )
                )
            except RuleError as error:
                # One unusable phrase is not a broken mode: the others still
                # start it, and the user is told which one Scout cannot use.
                log.warning("modes.phrase_skipped", mode=mode.name, problem=error)
    return rules


class ModeRunner:
    """Holds the modes, starts one, and stops it.

    Args:
        host: The plugin host every step goes through.
        guard: The Guard, for the ceiling. The same instance the host uses.
        connection: The database the modes are read from, or None for a core
            running without one -- in which case there are no modes.
        send: How to reach the shell, for `mode.changed` and `reminder.fired`.
        zone: The user's time zone, for saying when a mode ends.
        clock: What "now" means, for a mode with an end.
    """

    def __init__(
        self,
        host: PluginHost,
        guard: Guard,
        *,
        connection: Connection | None = None,
        send: Sender | None = None,
        reminders: Schedule | None = None,
        zone: str = DEFAULT_ZONE,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._host = host
        self._guard = guard
        self._connection = connection
        self._send = send
        self._reminders = reminders
        self._zone = zone
        self._clock = clock
        self._ending: asyncio.Task[None] | None = None
        self._active: Mode | None = None
        self._timed: set[str] = set()
        """The task ids this mode's timers were written against."""

    # What the `modes` plugin's tools call

    @property
    def active(self) -> str | None:
        return None if self._active is None else self._active.name

    def names(self) -> list[str]:
        return [mode.name for mode in self.modes()]

    def modes(self) -> list[Mode]:
        """Every mode in the table, by name."""
        if self._connection is None:
            return []
        return sorted(Store(self._connection).modes.all(), key=lambda mode: mode.name)

    def find(self, name: str) -> Mode | None:
        """A mode by name, or by one of its trigger phrases."""
        wanted = name.strip().casefold()
        for mode in self.modes():
            if mode.name.casefold() == wanted:
                return mode
            if any(phrase.casefold() == wanted for phrase in mode.trigger_phrases_json):
                return mode
        return None

    def rules(self) -> list[Rule]:
        """Router rules for every mode's trigger phrases."""
        return rules_for(self.modes())

    async def start(self, name: str, minutes: int | None = None) -> tuple[bool, str]:
        """Run a mode's steps in order. Returns whether it finished, and a line.

        Args:
            name: The mode, by name or by one of its phrases.
            minutes: End the mode after this long. None leaves it on until it is
                stopped.
        """
        mode = self.find(name)
        if mode is None:
            return False, f"There is no mode called {name}."

        try:
            steps = validate(mode, self._tiers())
        except ModeError as error:
            log.warning("modes.invalid", mode=mode.name, problem=error)
            return False, str(error)

        # The ceiling goes on before the first step, not after the last: the
        # steps were checked against it when the mode was validated, so there
        # is no window where a mode is running without its own limit.
        await self._activate(mode)
        ending = ""
        if minutes is not None:
            steps = _timed(steps, minutes)
            ends_at = self._clock() + timedelta(minutes=minutes)
            self._ending = asyncio.create_task(self._end_at(ends_at))
            ending = f" It ends {spoken(ends_at, now=self._clock(), zone=self._zone)}."

        run = ModeRun(mode=mode.name)
        for index, step in enumerate(steps):
            outcome = await self._run_step(index, step, mode)
            run.steps.append(outcome)
            if not outcome.succeeded and not outcome.optional:
                run.stopped_at = outcome
                break

        log.info(
            "modes.started",
            mode=mode.name,
            steps=len(run.steps),
            done=run.done,
            stopped_at=None if run.stopped_at is None else run.stopped_at.number,
        )
        return run.succeeded, run.message + ending

    async def stop(self) -> str:
        """Leave the active mode. The apps it opened stay open; the ceiling goes."""
        if self._active is None:
            return "No mode is on."
        for task_id in list(self._timed):
            if self._reminders is not None:
                self._reminders.cancel(task_id)
        self._cancel_the_end()
        return f"{await self._leave(self._active)} mode is off."

    async def close(self) -> None:
        """Stop counting down, because the core is closing."""
        ending = self._cancel_the_end()
        if ending is not None:
            with suppress(asyncio.CancelledError):
                await ending

    # Internals

    async def _leave(self, mode: Mode) -> str:
        """Give back what the mode took. The apps it opened stay open."""
        self._active = None
        self._guard.restrict(None, None)
        self._timed.clear()
        await self._announce(None, None)
        log.info("modes.stopped", mode=mode.name)
        return mode.name

    async def _end_at(self, moment: datetime) -> None:
        """Leave the mode at `moment`. Its reminder is left to say so."""
        while (left := (moment - self._clock()).total_seconds()) > 0:  # noqa: ASYNC110 - a clock has no event
            await asyncio.sleep(min(left, CHECK_SECONDS))
        self._ending = None
        if self._active is not None:
            await self._leave(self._active)

    def _cancel_the_end(self) -> asyncio.Task[None] | None:
        ending, self._ending = self._ending, None
        if ending is not None:
            ending.cancel()
        return ending

    def _tiers(self) -> dict[str, int]:
        """Every loaded tool's tier, by `plugin.tool`."""
        tiers: dict[str, int] = {}
        for plugin in self._host.plugins.values():
            for tool in plugin.manifest.tools:
                tiers[f"{plugin.id}.{tool.name}"] = int(tool.tier)
        return tiers

    async def _activate(self, mode: Mode) -> None:
        self._cancel_the_end()
        self._active = mode
        allowed = None if mode.allowed_tools_json is None else frozenset(mode.allowed_tools_json)
        self._guard.restrict(mode.name, allowed)
        await self._announce(mode.name, mode.allowed_tools_json)

    async def _run_step(self, index: int, step: ToolStep | TimerStep, mode: Mode) -> StepOutcome:
        if isinstance(step, TimerStep):
            return self._start_timer(index, step, mode)

        try:
            verdict, result = await self._host.call(step.plugin, step.tool, dict(step.arguments))
        except PluginLoadError as error:
            # `validate` checked the tools against the loaded ones a moment
            # ago, so this is a plugin that went away in between -- reported as
            # a step that did not run, not as a crash in the middle of a mode.
            return StepOutcome(
                index=index,
                label=step.describe,
                succeeded=False,
                detail=str(error),
                optional=step.optional,
            )
        if verdict.outcome is Outcome.REFUSED:
            return StepOutcome(
                index=index,
                label=step.describe,
                succeeded=False,
                detail=verdict.reason,
                optional=step.optional,
            )
        if verdict.outcome is Outcome.NEEDS_CONFIRMATION:
            # `validate` refuses a mode with a step above T1, so the only way
            # here is the untrusted-content rule raising a T1 to a question --
            # which a mode does not ask. It is reported as a step that did not
            # run, with the reason.
            return StepOutcome(
                index=index,
                label=step.describe,
                succeeded=False,
                detail=verdict.reason,
                optional=step.optional,
            )
        return StepOutcome(
            index=index,
            label=step.describe,
            succeeded=_succeeded(result),
            detail=result.message if result is not None else "nothing happened",
            optional=step.optional,
        )

    def _start_timer(self, index: int, step: TimerStep, mode: Mode) -> StepOutcome:
        """Write the task row and hand it to the scheduler."""
        fires_at = self._clock() + timedelta(minutes=step.minutes)
        row = self._write_task(step, mode, fires_at)
        self._timed.add(row.id)
        if self._reminders is not None:
            self._reminders.schedule(row)
        return StepOutcome(
            index=index,
            label=step.describe,
            succeeded=True,
            detail=f"{step.minutes} minutes",
            optional=step.optional,
        )

    def _write_task(self, step: TimerStep, mode: Mode, fires_at: datetime) -> Task:
        """A `tasks` row for the timer, so the reminder has something to fire.

        Without a database the row is not written and the scheduler still gets
        the task: the timer then fires from memory and is lost on a restart,
        which is better than a mode whose timer is silently dropped on a core
        with no key.
        """
        row = Task(
            id=str(uuid4()),
            title=f"{mode.name}: {step.describe}",
            due_at=fires_at,
            remind_at=fires_at,
            created_at=datetime.now(UTC),
        )
        if self._connection is None:
            return row
        return Store(self._connection).tasks.add(row)

    async def _announce(self, mode: str | None, allowed: list[str] | None) -> None:
        await self._frame(
            m.ModeChanged(payload=m.ModeChangedPayload(mode=mode, allowed_tools=allowed))
        )

    async def _frame(self, frame: Frame) -> None:
        if self._send is None:
            return
        await self._send(frame)


def _timed(steps: list[ToolStep | TimerStep], minutes: int) -> list[ToolStep | TimerStep]:
    """The steps, with one timer of the length the user asked for."""
    timers = [step for step in steps if isinstance(step, TimerStep)]
    timer = timers[0] if timers else TimerStep(minutes=minutes)
    kept: list[ToolStep | TimerStep] = [step for step in steps if isinstance(step, ToolStep)]
    return [*kept, timer.model_copy(update={"minutes": minutes})]


def _succeeded(result: Result | None) -> bool:
    return result is not None and result.succeeded
