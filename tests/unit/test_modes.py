"""Workspace modes: the steps, the ceiling, and what a failure means (T2.3).

`F11-workspace-modes.md`. The tests worth having here are the ones about going
wrong -- a step that fails, a mode that names a tool nobody loaded, a mode
whose own allowed tools would refuse its own steps -- because a mode that works
is visible the first time somebody says "study mode", and a mode that half
works is not.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from scout.guard import Guard, Outcome, Provenance
from scout.ipc import Frame
from scout.ipc import messages as m
from scout.modes import (
    MAX_STEPS,
    ModeError,
    ModeRunner,
    StepOutcome,
    TimerStep,
    ToolStep,
    parse_steps,
    rules_for,
    tool_names,
    validate,
)
from scout.plugins import PluginHost
from scout.router import RuleRouter
from scout.sdk import Capabilities, Result
from scout.store.models import Mode, Task

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"
NOW = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)


def a_mode(
    name: str = "study",
    *,
    steps: list[dict[str, Any]] | None = None,
    phrases: list[str] | None = None,
    allowed: list[str] | None = None,
) -> Mode:
    return Mode(
        id=f"mode-{name}",
        name=name,
        trigger_phrases_json=phrases if phrases is not None else [f"{name} mode"],
        steps_json=steps
        if steps is not None
        else [{"kind": "tool", "plugin": "apps", "tool": "open_app", "arguments": {"name": "x"}}],
        allowed_tools_json=allowed,
        created_at=NOW,
    )


# --- The steps --------------------------------------------------------------


def test_a_tool_step_and_a_timer_step_both_read() -> None:
    steps = parse_steps(
        [
            {"kind": "tool", "plugin": "apps", "tool": "open_app", "arguments": {"name": "x"}},
            {"kind": "timer", "minutes": 50, "label": "study timer"},
        ]
    )
    assert isinstance(steps[0], ToolStep)
    assert isinstance(steps[1], TimerStep)
    assert tool_names(steps) == ["apps.open_app"]


def test_a_mode_with_no_steps_does_nothing_and_says_so() -> None:
    with pytest.raises(ModeError, match="does nothing"):
        parse_steps([])


def test_a_steps_column_that_is_not_a_list_of_steps_is_a_mode_error() -> None:
    # The row is the user's to edit, so an unreadable one is reported as a bad
    # mode rather than crashing whatever was running at the time.
    with pytest.raises(ModeError, match="not readable"):
        parse_steps([{"kind": "tool", "plugin": "apps"}])


def test_a_step_of_an_unknown_kind_is_refused() -> None:
    with pytest.raises(ModeError):
        parse_steps([{"kind": "shell", "command": "del *"}])


def test_a_mode_cannot_be_a_program() -> None:
    too_many = [
        {"kind": "tool", "plugin": "apps", "tool": "open_app", "arguments": {"name": str(index)}}
        for index in range(MAX_STEPS + 1)
    ]
    with pytest.raises(ModeError, match=f"at most {MAX_STEPS}"):
        parse_steps(too_many)


# --- Validation -------------------------------------------------------------


def test_a_step_naming_a_tool_nobody_loaded_is_refused() -> None:
    with pytest.raises(ModeError, match="not loaded"):
        validate(a_mode(), {"web.open_url": 0})


def test_a_step_above_t1_is_refused_because_a_mode_does_not_ask() -> None:
    mode = a_mode(
        steps=[{"kind": "tool", "plugin": "dictation", "tool": "type_text", "arguments": {}}]
    )
    with pytest.raises(ModeError, match="above T1"):
        validate(mode, {"dictation.type_text": 2})


def test_a_mode_whose_own_list_would_refuse_its_own_steps_is_refused() -> None:
    mode = a_mode(allowed=["system.set_volume"])
    with pytest.raises(ModeError, match="its own allowed tools would refuse"):
        validate(mode, {"apps.open_app": 0})


def test_a_mode_with_no_list_at_all_is_fine() -> None:
    # `06-data-model.md`: allowed_tools_json null means the default set.
    assert validate(a_mode(), {"apps.open_app": 0})


# --- The trigger phrases ----------------------------------------------------


def test_every_trigger_phrase_becomes_a_rule_that_knows_its_mode() -> None:
    rules = rules_for([a_mode(phrases=["study mode", "padhai mode"])])
    assert [rule.phrase for rule in rules] == ["study mode", "padhai mode"]
    assert {rule.arguments["name"] for rule in rules} == {"study"}
    assert {rule.intent for rule in rules} == {"modes.start_mode"}


def test_a_hinglish_trigger_phrase_routes_to_the_mode_it_belongs_to() -> None:
    # The point of the fixed argument: nothing in "padhai mode" says "study".
    router = RuleRouter(rules_for([a_mode(phrases=["padhai mode"])]))
    decision = router.route("padhai mode")
    assert decision.route == "rule"
    assert decision.arguments == {"name": "study"}


def test_an_unusable_trigger_phrase_is_skipped_and_the_others_still_work() -> None:
    rules = rules_for([a_mode(phrases=["", "study mode"])])
    assert [rule.phrase for rule in rules] == ["study mode"]


# --- Running one ------------------------------------------------------------


class Recorder:
    """Collects the frames the runner sends to the shell."""

    def __init__(self) -> None:
        self.frames: list[Frame] = []

    async def __call__(self, frame: Frame) -> None:
        self.frames.append(frame)

    def of(self, kind: type[Frame]) -> list[Any]:
        return [frame for frame in self.frames if isinstance(frame, kind)]


class FakeStore:
    """Stands in for the `modes` table, so these tests need no database."""

    def __init__(self, modes: list[Mode]) -> None:
        self.modes = modes


def _ceiling(guard: Guard) -> tuple[str | None, frozenset[str] | None]:
    """What the Guard is restricted to, read fresh each time it is asked."""
    return guard.mode, guard.allowed_tools


class FakeSchedule:
    """The reminder scheduler, as a mode's timer uses it (T2.16).

    A mode's timer is a row with a time on it, handed to the same scheduler the
    user's own reminders go through; what this records is what was handed over.
    """

    def __init__(self) -> None:
        self.scheduled: list[Task] = []
        self.cancelled: list[str] = []

    def schedule(self, task: Task) -> None:
        self.scheduled.append(task)

    def cancel(self, task_id: str) -> None:
        self.cancelled.append(task_id)


def a_runner(
    modes: list[Mode],
    *,
    tools: dict[str, Any] | None = None,
    tiers: dict[str, int] | None = None,
    reminders: FakeSchedule | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> tuple[ModeRunner, Recorder, Guard, list[str]]:
    """A runner over fake plugins, so a step's success is this test's choice."""
    called: list[str] = []
    guard = Guard()
    host = PluginHost(guard, Capabilities())
    host.load(PLUGINS / "apps")
    host.load(PLUGINS / "system")
    host.load(PLUGINS / "modes")

    async def fake(plugin: str, tool: str, arguments: dict[str, Any], **_: object) -> Any:
        called.append(f"{plugin}.{tool}")
        verdict = host.tool_call(plugin, tool, arguments)
        decision = guard.check(verdict, Provenance())
        outcome = (tools or {}).get(f"{plugin}.{tool}", Result.ok("done"))
        if isinstance(outcome, BaseException):
            raise outcome
        return decision, outcome

    host.call = fake  # type: ignore[method-assign]
    recorder = Recorder()
    runner = ModeRunner(host, guard, send=recorder, reminders=reminders, clock=clock)
    runner.modes = lambda: sorted(modes, key=lambda mode: mode.name)  # type: ignore[method-assign]
    return runner, recorder, guard, called


@pytest.mark.asyncio
async def test_the_steps_run_in_the_order_they_are_written() -> None:
    mode = a_mode(
        steps=[
            {"kind": "tool", "plugin": "system", "tool": "set_volume", "arguments": {"percent": 1}},
            {"kind": "tool", "plugin": "apps", "tool": "open_app", "arguments": {"name": "x"}},
        ]
    )
    runner, _, _, called = a_runner([mode])
    started, message = await runner.start("study")
    assert started
    assert called == ["system.set_volume", "apps.open_app"]
    assert "study mode is on" in message


@pytest.mark.asyncio
async def test_a_failing_required_step_names_itself_and_the_rest_do_not_run() -> None:
    mode = a_mode(
        steps=[
            {
                "kind": "tool",
                "plugin": "apps",
                "tool": "open_app",
                "arguments": {"name": "x"},
                "label": "the editor",
            },
            {"kind": "tool", "plugin": "system", "tool": "set_volume", "arguments": {"percent": 1}},
        ]
    )
    runner, _, _, called = a_runner(
        [mode], tools={"apps.open_app": Result.failed("no such app", code="not_found")}
    )
    started, message = await runner.start("study")
    assert not started
    assert called == ["apps.open_app"]
    assert "step 1" in message
    assert "the editor" in message
    assert "no such app" in message


@pytest.mark.asyncio
async def test_a_failing_optional_step_is_named_and_the_rest_still_run() -> None:
    mode = a_mode(
        steps=[
            {
                "kind": "tool",
                "plugin": "apps",
                "tool": "open_app",
                "arguments": {"name": "x"},
                "label": "the editor",
                "optional": True,
            },
            {"kind": "tool", "plugin": "system", "tool": "set_volume", "arguments": {"percent": 1}},
        ]
    )
    runner, _, _, called = a_runner(
        [mode], tools={"apps.open_app": Result.failed("no such app", code="not_found")}
    )
    started, message = await runner.start("study")
    assert started
    assert called == ["apps.open_app", "system.set_volume"]
    assert "the editor" in message


@pytest.mark.asyncio
async def test_there_is_no_mode_by_that_name() -> None:
    runner, _, _, called = a_runner([a_mode()])
    started, message = await runner.start("gaming")
    assert not started
    assert "no mode called gaming" in message
    assert called == []


@pytest.mark.asyncio
async def test_a_trigger_phrase_starts_the_mode_as_well_as_its_name() -> None:
    runner, _, _, _ = a_runner([a_mode(phrases=["padhai mode"])])
    started, _ = await runner.start("padhai mode")
    assert started


# --- The ceiling ------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_mode_narrows_what_the_guard_allows_and_stopping_gives_it_back() -> None:
    mode = a_mode(
        "focus",
        steps=[
            {"kind": "tool", "plugin": "system", "tool": "set_volume", "arguments": {"percent": 0}}
        ],
        allowed=["system.set_volume"],
    )
    runner, recorder, guard, _ = a_runner([mode])
    assert _ceiling(guard) == (None, None)

    await runner.start("focus")
    assert _ceiling(guard) == ("focus", frozenset({"system.set_volume"}))

    changed = recorder.of(m.ModeChanged)
    assert changed[0].payload.mode == "focus"
    assert changed[0].payload.allowed_tools == ["system.set_volume"]

    said = await runner.stop()
    assert "focus mode is off" in said
    assert _ceiling(guard) == (None, None)
    assert recorder.of(m.ModeChanged)[-1].payload.mode is None


@pytest.mark.asyncio
async def test_stopping_when_nothing_is_on_says_so() -> None:
    runner, recorder, _, _ = a_runner([a_mode()])
    assert await runner.stop() == "No mode is on."
    assert recorder.of(m.ModeChanged) == []


@pytest.mark.asyncio
async def test_a_mode_whose_steps_the_loaded_tools_cannot_satisfy_changes_nothing() -> None:
    # Refused before the ceiling goes on: a mode that cannot run does not get
    # to narrow what the rest of Scout may do.
    mode = a_mode(steps=[{"kind": "tool", "plugin": "web", "tool": "open_url", "arguments": {}}])
    runner, _, guard, called = a_runner([mode])
    started, message = await runner.start("study")
    assert not started
    assert "not loaded" in message
    assert _ceiling(guard) == (None, None)
    assert called == []


# --- The timer --------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_timer_step_becomes_a_reminder_fifty_minutes_out() -> None:
    """T2.16: the timer is a `tasks` row handed to the scheduler, not a sleep.

    A sleeping task was lost the moment the core restarted -- a forty-minute
    study timer, gone, with nothing to say so. The row survives, so the
    scheduler reads it back; what fires it is covered in `test_reminders.py`.
    """
    mode = a_mode(steps=[{"kind": "timer", "minutes": 50, "label": "study timer"}])
    schedule = FakeSchedule()
    runner, _, _, _ = a_runner([mode], reminders=schedule)

    started, message = await runner.start("study")

    assert started
    assert "all 1 steps" in message
    assert len(schedule.scheduled) == 1
    timer = schedule.scheduled[0]
    assert timer.title == "study: study timer"
    assert timer.remind_at is not None
    minutes = (timer.remind_at - datetime.now(UTC)).total_seconds() / 60
    assert 49 < minutes <= 50


@pytest.mark.asyncio
async def test_stopping_a_mode_cancels_a_timer_that_has_not_fired() -> None:
    mode = a_mode(steps=[{"kind": "timer", "minutes": 50, "label": "study timer"}])
    schedule = FakeSchedule()
    runner, recorder, _, _ = a_runner([mode], reminders=schedule)
    await runner.start("study")

    await runner.stop()

    assert schedule.cancelled == [schedule.scheduled[0].id]
    assert recorder.of(m.ReminderFired) == []


# --- A mode for a while (T3.29) ---------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 3, 14, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def pass_minutes(self, minutes: float) -> None:
        self.now += timedelta(minutes=minutes)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    monkeypatch.setattr("scout.modes.runner.CHECK_SECONDS", 0.005)
    return Clock()


async def _settle(runner: ModeRunner) -> str | None:
    """Give the countdown time to look at the clock. Returns the mode that is on."""
    await asyncio.sleep(0.05)
    return runner.active


async def test_ac10_a_mode_with_a_duration_ends_by_itself(clock: Clock) -> None:
    mode = a_mode(allowed=["apps.open_app"])
    runner, recorder, guard, called = a_runner([mode], clock=clock)

    started, message = await runner.start("study", minutes=60)

    assert started
    assert message.endswith("It ends today at 6:30 pm."), "read back, so a wrong hour is heard"
    clock.pass_minutes(59)
    assert await _settle(runner) == "study"
    before = list(called)

    clock.pass_minutes(1)
    assert await _settle(runner) is None
    assert _ceiling(guard) == (None, None)
    assert recorder.of(m.ModeChanged)[-1].payload.mode is None
    assert called == before, "ending closes nothing"


async def test_the_users_hour_replaces_the_modes_own_timer(clock: Clock) -> None:
    """One reminder, at the hour that was asked for: that is how the user hears of it."""
    mode = a_mode(steps=[{"kind": "timer", "minutes": 25, "label": "focus timer"}])
    schedule = FakeSchedule()
    runner, _, _, _ = a_runner([mode], reminders=schedule, clock=clock)

    await runner.start("study", minutes=60)

    assert [(row.title, row.remind_at) for row in schedule.scheduled] == [
        ("study: focus timer", clock.now + timedelta(minutes=60))
    ]
    clock.pass_minutes(60)
    await _settle(runner)
    assert schedule.cancelled == [], "the reminder is what says the hour is up"


async def test_a_mode_without_a_timer_gets_one_for_the_hour(clock: Clock) -> None:
    schedule = FakeSchedule()
    runner, _, _, _ = a_runner([a_mode()], reminders=schedule, clock=clock)

    await runner.start("study", minutes=60)

    assert [row.remind_at for row in schedule.scheduled] == [clock.now + timedelta(minutes=60)]


async def test_a_mode_that_stopped_half_way_still_ends(clock: Clock) -> None:
    """Its limit is on although a step failed, so its hour has to end too."""
    mode = a_mode(allowed=["apps.open_app"])
    failing = {"apps.open_app": Result.failed("not found")}
    runner, _, guard, _ = a_runner([mode], tools=failing, clock=clock)

    started, _ = await runner.start("study", minutes=10)
    assert not started
    clock.pass_minutes(10)
    await _settle(runner)

    assert _ceiling(guard) == (None, None)


@pytest.mark.parametrize("then", ["started again", "stopped"])
async def test_an_hour_that_was_overtaken_ends_nothing(clock: Clock, then: str) -> None:
    runner, _, _, _ = a_runner([a_mode()], clock=clock)
    await runner.start("study", minutes=10)

    if then == "stopped":
        await runner.stop()
    await runner.start("study")
    clock.pass_minutes(10)

    assert await _settle(runner) == "study", "this one was started without an end"


async def test_closing_the_core_leaves_no_countdown(clock: Clock) -> None:
    runner, _, _, _ = a_runner([a_mode()], clock=clock)
    await runner.start("study", minutes=10)
    running = asyncio.all_tasks()

    await runner.close()

    assert asyncio.all_tasks() < running


async def test_the_tool_passes_the_minutes_on_and_refuses_a_silly_number() -> None:
    asked: list[tuple[str, int | None]] = []

    class Modes:
        active = None

        async def start(self, name: str, minutes: int | None = None) -> tuple[bool, str]:
            asked.append((name, minutes))
            return True, "on"

        async def stop(self) -> str:
            return ""

        def names(self) -> list[str]:
            return []

    host = PluginHost(Guard(), Capabilities(modes=Modes()))
    host.load(PLUGINS / "modes")

    await host.call("modes", "start_mode", {"name": "focus", "minutes": 60})
    await host.call("modes", "start_mode", {"name": "focus"})
    assert asked == [("focus", 60), ("focus", None)]
    for minutes in (0, 601):
        verdict, result = await host.call(
            "modes", "start_mode", {"name": "focus", "minutes": minutes}
        )
        assert verdict.outcome is Outcome.REFUSED
        assert result is None
    assert len(asked) == 2


# --- What the user is told --------------------------------------------------


def test_a_step_is_numbered_the_way_a_person_counts() -> None:
    assert StepOutcome(index=0, label="notes", succeeded=True, detail="").number == 1


@pytest.mark.asyncio
async def test_listing_the_modes_says_which_one_is_on() -> None:
    runner, _, _, _ = a_runner([a_mode("study"), a_mode("focus")])
    assert runner.names() == ["focus", "study"]
    assert runner.active is None
    await runner.start("study")
    assert runner.active == "study"


@pytest.mark.asyncio
async def test_a_step_the_guard_refuses_is_reported_as_the_step_that_failed() -> None:
    """The Guard says no, not the tool: `key` has an enum and "del" is not in it."""
    mode = a_mode(
        steps=[
            {
                "kind": "tool",
                "plugin": "system",
                "tool": "media_key",
                "arguments": {"key": "del"},
                "label": "the music",
            }
        ]
    )
    runner, _, _, _ = a_runner([mode])
    started, message = await runner.start("study")
    assert not started
    assert "step 1" in message
    assert "the music" in message
