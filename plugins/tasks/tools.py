"""The `tasks` plugin: say it once and it is kept (T2.15).

`F14-tasks-and-reminders.md`. The rows, the time resolution and the status
rules are the core's (`scout.capabilities.tasks`); what is here is the four
tools and the sentences they say back.

Two of those sentences carry the weight of the feature. **A resolved reminder
is read back** -- "I will remind you tomorrow at 6 pm" -- because §4.2 wants a
misunderstanding heard now rather than at six. **A time Scout could not read is
said out loud too**, with the task still kept (§4.3): a task saved quietly
without the reminder the user asked for is the one failure they would not find
out about until it was too late to matter.
"""

from __future__ import annotations

from typing import Final

from scout.sdk import DETAIL, Context, Result
from scout.when import spoken

MOST_READ_BACK: Final = 10
"""How many open tasks a spoken reply names before it starts counting.

A list read aloud stops being a list somewhere around ten; the panel shows
them all (`tasks.listed`, T2.16).
"""


async def add_task(
    ctx: Context,
    title: str,
    notes: str | None = None,
    due_at: str | None = None,
    remind_at: str | None = None,
) -> Result:
    """Keep a task, with an optional reminder."""
    if not title.strip():
        return Result.failed("I did not catch what the task is", code="empty")

    row = await ctx.tasks.add(title, notes=notes, due_at=due_at, remind_at=remind_at)

    if row.remind_at is not None:
        when = spoken(row.remind_at, now=ctx.tasks.now(), zone=ctx.tasks.zone)
        message = f"Kept: {row.title}. I will remind you {when}."
    elif remind_at:
        # §4.3: say what could not be read. The task is kept either way.
        message = (
            f"Kept: {row.title}. I could not work out when "
            f"{remind_at!r} is, so there is no reminder on it."
        )
    else:
        message = f"Kept: {row.title}."

    return Result.ok(message, task_id=row.id, reminder=row.remind_at is not None)


async def list_tasks(ctx: Context, status: str | None = None) -> Result:
    """The user's tasks, open ones by default."""
    wanted = status or "open"
    rows = await ctx.tasks.listed(wanted)
    if not rows:
        nothing = "Nothing is open." if wanted == "open" else f"Nothing is {wanted}."
        return Result.ok(nothing, status=wanted, count=0)

    now = ctx.tasks.now()
    named = rows[:MOST_READ_BACK]
    lines = [
        row.title
        if row.remind_at is None
        else f"{row.title}, {spoken(row.remind_at, now=now, zone=ctx.tasks.zone)}"
        for row in named
    ]
    rest = len(rows) - len(named)
    ending = f", and {rest} more" if rest else ""
    count = f"{len(rows)} {'task' if len(rows) == 1 else 'tasks'}"
    return Result.ok(
        f"You have {count} {wanted}: {'; '.join(lines)}{ending}.",
        status=wanted,
        count=len(rows),
        ids=[row.id for row in named],
        # Every one, and not only those read out: the user may name one that was
        # only counted. One line each, whatever is in the title.
        **{DETAIL: "\n".join(f"{row.id}: {' '.join(row.title.split())}" for row in rows)},
    )


async def complete_task(ctx: Context, task_id: str) -> Result:
    """Mark a task done, keeping the row."""
    row = await ctx.tasks.complete(task_id)
    if row is None:
        return Result.failed("I could not find an open task with that id", code="not_found")
    return Result.ok(f"Done: {row.title}.", task_id=row.id)


async def cancel_task(ctx: Context, task_id: str) -> Result:
    """Cancel a task, keeping the row."""
    row = await ctx.tasks.cancel(task_id)
    if row is None:
        return Result.failed("I could not find an open task with that id", code="not_found")
    return Result.ok(f"Cancelled: {row.title}.", task_id=row.id)
