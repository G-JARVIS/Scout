"""The lines Scout says when it starts (F16, T2.21).

Composing is tested apart from sending, which is the point of splitting them:
the order, the cap, the empty case and the settings are all rules about the
lines, and none of them needs a shell, a speaker or a real clock.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from scout.briefing import MOST_TITLES, Briefing, BriefingMode
from scout.store.models import Task

ZONE = "Asia/Kolkata"
# 2026-03-14 18:00 IST, which is 12:30 UTC. A zone with a half-hour offset is
# deliberate: an off-by-one-zone bug shows up as a wrong day, not a wrong hour.
NOW = datetime(2026, 3, 14, 12, 30, tzinfo=UTC)


def a_task(
    title: str, *, remind_at: datetime | None = None, due_at: datetime | None = None
) -> Task:
    return Task(
        id=str(uuid4()),
        title=title,
        remind_at=remind_at,
        due_at=due_at,
        created_at=NOW,
    )


class FakeTasks:
    """F14's task store, with the rows a test wants in it."""

    def __init__(self, tasks: list[Task], *, zone: str = ZONE) -> None:
        self._tasks = tasks
        self._zone = zone
        self.asked: list[str] = []

    @property
    def zone(self) -> str:
        return self._zone

    def now(self) -> datetime:
        return NOW

    async def listed(self, status: str = "open") -> list[Task]:
        self.asked.append(status)
        return list(self._tasks)


async def test_the_briefing_names_the_count_the_titles_and_the_times() -> None:
    """AC1: two open tasks and a reminder today."""
    tasks = FakeTasks(
        [
            a_task("submit the fee receipt", remind_at=NOW + timedelta(hours=2)),
            a_task("email the professor"),
        ]
    )

    lines = await Briefing(tasks).compose()

    assert [line.kind for line in lines] == ["greeting", "tasks", "reminders"]
    assert lines[1].text == "2 open tasks: submit the fee receipt and email the professor."
    assert lines[2].text == "1 reminder today: submit the fee receipt at 8 pm."


async def test_it_reads_the_open_tasks_and_nothing_else() -> None:
    """§4.7 and AC7: it calls one read, and no tool."""
    tasks = FakeTasks([a_task("email the professor")])

    await Briefing(tasks).compose()

    assert tasks.asked == ["open"]


async def test_at_most_three_titles() -> None:
    tasks = FakeTasks([a_task(f"task {number}") for number in range(7)])

    lines = await Briefing(tasks).compose()

    assert "7 open tasks" in lines[1].text
    for number in range(MOST_TITLES):
        assert f"task {number}" in lines[1].text
    assert "task 3" not in lines[1].text


async def test_one_task_reads_as_one() -> None:
    tasks = FakeTasks([a_task("email the professor")])

    lines = await Briefing(tasks).compose()

    assert lines[1].text == "1 open task: email the professor."


async def test_nothing_due_still_says_something() -> None:
    """AC2: one line, so the user can tell it is working."""
    lines = await Briefing(FakeTasks([])).compose()

    assert [line.kind for line in lines] == ["greeting", "nothing"]
    assert lines[1].text == "Nothing is due today."


async def test_a_reminder_on_another_day_is_not_today() -> None:
    tasks = FakeTasks(
        [
            a_task("fees", remind_at=NOW + timedelta(days=1)),
            a_task("laundry", remind_at=NOW - timedelta(days=1)),
        ]
    )

    lines = await Briefing(tasks).compose()

    assert [line.kind for line in lines] == ["greeting", "tasks"]


async def test_a_reminder_late_tonight_is_still_today_in_the_users_zone() -> None:
    """23:30 IST is 18:00 UTC -- the next day in UTC terms is a different bug."""
    tasks = FakeTasks([a_task("submit the form", remind_at=NOW + timedelta(hours=5))])

    lines = await Briefing(tasks).compose()

    assert lines[-1].kind == "reminders"
    assert "at 11 pm" in lines[-1].text


async def test_the_minutes_are_said_only_when_there_are_some() -> None:
    tasks = FakeTasks([a_task("call home", remind_at=NOW + timedelta(hours=2, minutes=15))])

    lines = await Briefing(tasks).compose()

    assert "at 8:15 pm" in lines[-1].text


async def test_two_reminders_read_as_a_sentence() -> None:
    tasks = FakeTasks(
        [
            a_task("fees", remind_at=NOW + timedelta(hours=1)),
            a_task("call home", remind_at=NOW + timedelta(hours=2)),
        ]
    )

    lines = await Briefing(tasks).compose()

    assert lines[-1].text == "2 reminders today: fees at 7 pm and call home at 8 pm."


async def test_the_greeting_uses_a_name_when_a_memory_holds_one() -> None:
    async def name() -> str | None:
        return "Gandharva"

    lines = await Briefing(FakeTasks([]), name=name).compose()

    assert lines[0].text == "Hello, Gandharva."


async def test_without_a_name_it_still_greets() -> None:
    """§12: the name is the only part that depends on memory being there."""
    lines = await Briefing(FakeTasks([])).compose()

    assert lines[0].text == "Hello."


@pytest.mark.parametrize(("mode", "spoken"), [("on", True), ("silent", False)])
async def test_silent_shows_the_same_lines_and_says_none_of_them(
    mode: BriefingMode, spoken: bool
) -> None:
    """AC4 and §4.6: `silent` is for a shared room, not a different briefing."""
    tasks = FakeTasks([a_task("email the professor")])

    briefing = Briefing(tasks, mode=mode)
    lines = await briefing.compose()

    assert briefing.spoken is spoken
    assert [line.kind for line in lines] == ["greeting", "tasks"]


async def test_off_composes_nothing_at_all() -> None:
    """AC6: nothing shown and nothing spoken."""
    tasks = FakeTasks([a_task("email the professor")])

    assert await Briefing(tasks, mode="off").compose() == ()
    assert tasks.asked == [], "a briefing that is off does not read the tasks either"


async def test_an_unknown_time_zone_does_not_lose_the_briefing() -> None:
    """A bad `settings.timezone` costs the reminder times, not the greeting."""
    tasks = FakeTasks([a_task("fees", remind_at=NOW)], zone="Mars/Olympus")

    lines = await Briefing(tasks).compose()

    assert lines[0].kind == "greeting"
    assert lines[1].kind == "tasks"
