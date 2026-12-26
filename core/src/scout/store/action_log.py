"""Reading the audit log, for the panel that shows it (T3.2, T3.3).

`F17-action-log-and-undo.md` §4: a page of rows, newest first; whether each can
be taken back; and whether the whole log adds up. Nothing here writes. The undo
is a tool call like any other and is recorded by `records.record_action`, which
is the only way a row gets into the table.

What a tool stored to undo with stays here. A page says *that* an action can be
undone and never *how*: the data is not masked, since a masked value could not
be put back (F17 §7).
"""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Final, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator

from scout.store.connection import Connection
from scout.store.models import Action
from scout.store.records import verify_chain
from scout.store.repositories import ActionRepository
from scout.when import DEFAULT_ZONE

__all__ = [
    "PAGE",
    "ActionEntry",
    "CannotUndoError",
    "LogCheck",
    "LogFilter",
    "LogPage",
    "LogProblem",
    "LogQueryError",
    "check_log",
    "read_page",
    "to_undo",
]

PAGE: Final = 50
"""F17 §4.1: how many rows the panel is given at a time."""

MAX_PROBLEMS: Final = 50
"""A log rewritten from end to end has a problem on every row, and a frame has a
size. The first few say as much as all of them."""

_CURSOR: Final = re.compile(r"[0-9]{1,18}")

_UNDONE: Final = "EXISTS (SELECT 1 FROM actions u WHERE u.undoes = a.id AND u.status = 'ok')"
"""ADR 0013: only an undo that worked took anything back."""

_SHOWN: Final = f"CASE WHEN {_UNDONE} THEN 'undone' ELSE a.status END"


class LogQueryError(ValueError):
    """The panel asked for something the log cannot be asked for."""


class CannotUndoError(Exception):
    """This action cannot be taken back. The message is for the user."""


class LogFilter(BaseModel):
    """What to leave out. Each field narrows; none widens."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    status: Literal["ok", "failed", "refused", "undone"] | None = None
    plugin_id: str | None = Field(default=None, min_length=1, max_length=100)
    day: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")

    @field_validator("day")
    @classmethod
    def _is_a_day(cls, value: str | None) -> str | None:
        if value is not None:
            date.fromisoformat(value)
        return value


class ActionEntry(BaseModel):
    """One row as the shell sees it (`05-ipc-protocol.md` §9)."""

    model_config = ConfigDict(frozen=True)

    action_id: UUID
    command_id: UUID
    created_at: datetime
    plugin_id: str
    tool: str
    args: dict[str, Any]
    risk_tier: int
    confirmation: Literal["none", "voice", "click", "typed", "denied"]
    status: Literal["ok", "failed", "refused", "undone"]
    error: str | None
    undoable: bool
    undoes: UUID | None


class LogPage(BaseModel):
    model_config = ConfigDict(frozen=True)

    rows: tuple[ActionEntry, ...]
    next_cursor: str | None


class LogProblem(BaseModel):
    model_config = ConfigDict(frozen=True)

    action_id: UUID | None
    problem: str


class LogCheck(BaseModel):
    model_config = ConfigDict(frozen=True)

    checked: int
    ok: bool
    problems: tuple[LogProblem, ...]


def read_page(
    connection: Connection,
    wanted: LogFilter,
    *,
    zone: str,
    limit: int = PAGE,
    cursor: str | None = None,
) -> LogPage:
    """One page of the log, newest first.

    Args:
        connection: The open store.
        wanted: What to leave out.
        zone: Whose midnight a `day` runs between, from `settings.timezone`.
        limit: At most this many rows.
        cursor: The `next_cursor` of the page before. It is a place in the log
            and not a count, so an action recorded between two pages neither
            repeats a row nor skips one.

    Raises:
        LogQueryError: The cursor is not one this function gave out, or the day
            is one no calendar reaches.
    """
    clauses, values = ["1 = 1"], list[object]()
    if cursor is not None:
        if _CURSOR.fullmatch(cursor) is None:
            raise LogQueryError("that is not a place in the log")
        clauses.append("a.rowid < ?")
        values.append(int(cursor))
    if wanted.status is not None:
        clauses.append(f"{_SHOWN} = ?")
        values.append(wanted.status)
    if wanted.plugin_id is not None:
        clauses.append("a.plugin_id = ?")
        values.append(wanted.plugin_id)
    if wanted.day is not None:
        clauses.append("a.created_at >= ? AND a.created_at < ?")
        values.extend(_day(wanted.day, zone))

    # One more than was asked for, which is how to know there is another page.
    found = connection.execute(
        "SELECT a.rowid, a.id, a.command_id, a.created_at, a.plugin_id, a.tool, a.args_json, "
        f"a.risk_tier, a.confirmation, {_SHOWN}, a.error, a.undo_json IS NOT NULL, a.undoes "
        f"FROM actions a WHERE {' AND '.join(clauses)} ORDER BY a.rowid DESC LIMIT ?",
        (*values, limit + 1),
    ).fetchall()
    rows = tuple(
        ActionEntry(
            action_id=UUID(row[1]),
            command_id=UUID(row[2]),
            created_at=datetime.fromisoformat(row[3]),
            plugin_id=row[4],
            tool=row[5],
            args=json.loads(row[6]),
            risk_tier=row[7],
            confirmation=row[8],
            status=row[9],
            error=row[10],
            undoable=row[9] == "ok" and bool(row[11]) and row[12] is None,
            undoes=None if row[12] is None else UUID(row[12]),
        )
        for row in found[:limit]
    )
    more = len(found) > limit
    return LogPage(rows=rows, next_cursor=str(found[limit - 1][0]) if more else None)


def to_undo(connection: Connection, action_id: UUID) -> Action:
    """The action to take back, once it is certain that it can be.

    Raises:
        CannotUndoError: There is no such action, it did not happen, it left
            nothing to undo with, it is an undo, or it has been undone.
    """
    action = ActionRepository(connection).get(str(action_id))
    if action is None:
        raise CannotUndoError("That action is not in the log any more.")
    if action.status != "ok" or action.undo_json is None or action.undoes is not None:
        raise CannotUndoError("That action cannot be undone.")
    undone = connection.execute(
        "SELECT 1 FROM actions WHERE undoes = ? AND status = 'ok'", (action.id,)
    ).fetchone()
    if undone is not None:
        raise CannotUndoError("That action has already been undone.")
    return action


def check_log(connection: Connection) -> LogCheck:
    """Whether the log adds up, in the form the panel shows it (F17 §4.9)."""
    broken = verify_chain(connection)
    checked = int(connection.execute("SELECT count(*) FROM actions").fetchone()[0])
    return LogCheck(
        checked=checked,
        ok=not broken,
        problems=tuple(
            LogProblem(action_id=_as_id(link.action_id), problem=link.problem)
            for link in broken[:MAX_PROBLEMS]
        ),
    )


def _as_id(text: str) -> UUID | None:
    """None for the log as a whole, and for an id somebody has overwritten."""
    try:
        return UUID(text)
    except ValueError:
        return None


def _day(day: str, zone: str) -> tuple[str, str]:
    """Where a day begins and ends, as `created_at` is written."""
    try:
        where = ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError):
        where = ZoneInfo(DEFAULT_ZONE)
    first = date.fromisoformat(day)
    try:
        start, end = (
            datetime.combine(each, time.min, tzinfo=where).astimezone(UTC).isoformat()
            for each in (first, first + timedelta(days=1))
        )
    except OverflowError as error:
        raise LogQueryError("that is not a day the log could reach") from error
    return start, end
