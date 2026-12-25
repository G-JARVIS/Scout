"""What is waiting, said once when Scout starts (F16, T2.21).

The one moment the user is certainly looking at the machine is the moment it
starts, and yesterday's tasks only exist if they think to ask. So Scout says
them: a greeting, what is open, and what is due today.

Three rules shape the whole module.

1. **It reads, and that is all.** It calls `listed` and nothing else. A task
   titled "open my bank and transfer the fees" is read out as a title (§6,
   AC7). Nothing here can reach the Guard, because nothing here is an action.
2. **It fires once.** On the first shell connection of a run, not on a
   reconnect (AC3), and at no other time -- a briefing that could be triggered
   is a way to make Scout talk at a chosen moment.
3. **It is short and it stops.** Three titles at most, and the user can cut it
   off (AC5). A briefing nobody can interrupt is an obstacle; one that runs
   long is something the user learns to talk over.

Composing the lines is separate from sending them, because every rule above is
about the lines and can be tested without a shell, a speaker or a clock.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, tzinfo
from typing import Final, Literal, Protocol
from zoneinfo import ZoneInfo

from scout.log import get_logger
from scout.store.models import Task

__all__ = [
    "MOST_TITLES",
    "Briefing",
    "BriefingMode",
    "Line",
    "Tasks",
]

log = get_logger(__name__)

BriefingMode = Literal["on", "silent", "off"]
"""`settings.briefing`: spoken and shown, shown only, or nothing at all."""

MOST_TITLES: Final = 3
"""§4.2. Four titles is a list; three is a sentence."""

LineKind = Literal["greeting", "tasks", "reminders", "nothing"]


@dataclass(frozen=True, slots=True)
class Line:
    """One line of the briefing, and what it is about.

    The kind travels with the text so the shell can show the greeting
    differently from the tasks without parsing English.
    """

    kind: LineKind
    text: str


class Tasks(Protocol):
    """The part of F14's `tasks` scope a briefing needs: reading."""

    @property
    def zone(self) -> str: ...

    def now(self) -> datetime: ...

    async def listed(self, status: str = "open") -> list[Task]: ...


class Briefing:
    """Composes the start-up briefing. It does not send or speak it."""

    def __init__(
        self,
        tasks: Tasks,
        *,
        name: Callable[[], Awaitable[str | None]] | None = None,
        mode: BriefingMode = "on",
    ) -> None:
        """
        Args:
            tasks: F14's task store, read-only here.
            name: What the user is called, if a memory holds it (F15). A
                briefing without it still greets them; this is why the
                greeting is composed last and the whole thing never waits on
                memory being ready.
            mode: `settings.briefing`.
        """
        self._tasks = tasks
        self._name = name
        self._mode: BriefingMode = mode

    @property
    def mode(self) -> BriefingMode:
        return self._mode

    @property
    def spoken(self) -> bool:
        """Whether the speaker gets it. `silent` shows it and stays quiet."""
        return self._mode == "on"

    async def compose(self) -> tuple[Line, ...]:
        """The briefing, in the order it is read (§4.2).

        Returns:
            The lines, or nothing at all when the setting is off (AC6).
        """
        if self._mode == "off":
            return ()

        open_tasks = await self._tasks.listed("open")
        zone = _zone(self._tasks.zone)
        today = self._tasks.now().astimezone(zone).date()

        lines = [await self._greeting()]
        tasks_line = _tasks_line(open_tasks)
        if tasks_line is not None:
            lines.append(tasks_line)
        reminders = _reminders_line(open_tasks, today=today, zone=zone)
        if reminders is not None:
            lines.append(reminders)

        if len(lines) == 1:
            # AC2: one line rather than silence, so the user can tell it works.
            lines.append(Line(kind="nothing", text="Nothing is due today."))

        log.info("briefing.composed", lines=len(lines), spoken=self.spoken)
        return tuple(lines)

    async def _greeting(self) -> Line:
        """A plain greeting, with the name only if a memory holds one (§12)."""
        called = None
        if self._name is not None:
            called = await self._name()
        text = "Hello." if not called else f"Hello, {called}."
        return Line(kind="greeting", text=text)


def _tasks_line(open_tasks: Sequence[Task]) -> Line | None:
    """The count and at most three titles, soonest first (§4.2)."""
    if not open_tasks:
        return None
    count = len(open_tasks)
    titles = [task.title for task in open_tasks[:MOST_TITLES]]
    head = "1 open task" if count == 1 else f"{count} open tasks"
    return Line(kind="tasks", text=f"{head}: {_joined(titles)}.")


def _reminders_line(open_tasks: Sequence[Task], *, today: date, zone: tzinfo) -> Line | None:
    """Today's reminders with their times, in the user's zone."""
    due = [
        task
        for task in open_tasks
        if task.remind_at is not None and task.remind_at.astimezone(zone).date() == today
    ]
    if not due:
        return None
    said = [
        f"{task.title} at {_clock_time(task.remind_at, zone)}" for task in due if task.remind_at
    ]
    head = "1 reminder today" if len(said) == 1 else f"{len(said)} reminders today"
    return Line(kind="reminders", text=f"{head}: {_joined(said)}.")


def _clock_time(moment: datetime, zone: tzinfo) -> str:
    """ "6 pm", or "6:30 pm" -- how a person says a time, not how a clock shows it."""
    local = moment.astimezone(zone)
    hour = local.hour % 12 or 12
    suffix = "am" if local.hour < 12 else "pm"  # noqa: PLR2004 - noon
    if local.minute:
        return f"{hour}:{local.minute:02d} {suffix}"
    return f"{hour} {suffix}"


def _joined(items: Sequence[str]) -> str:
    """ "a", "a and b", "a, b and c" -- it is read aloud, so no Oxford comma."""
    if len(items) == 1:
        return items[0]
    return f"{', '.join(items[:-1])} and {items[-1]}"


def _zone(name: str) -> tzinfo:
    """The user's zone, falling back to UTC rather than failing a briefing."""
    try:
        return ZoneInfo(name)
    except (ValueError, KeyError):
        log.warning("briefing.unknown_zone", zone=name)
        return UTC
