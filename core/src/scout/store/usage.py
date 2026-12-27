"""How much Scout was used, and how well it went (F23, T3.16).

Two places hold it. `metrics_daily` has a row for each day with two counters, a
time and the day's tokens, and it outlives the commands it was counted from.
`commands` has the times themselves for as long as they are kept, which is the
only thing a median can be worked out from.

Nothing here reads what was said. A row is how many, how long and whether it
worked, and it never leaves the laptop.

A command that waited for the user is counted and left out of every time:
`commands.total_ms` runs from the trigger to the end, and that is somebody
reading a question, not Scout being slow (F23 §4.7).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from statistics import median
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from scout.log import get_logger
from scout.store.connection import Connection
from scout.store.models import MetricsDay
from scout.store.repositories import Store
from scout.when import day_bounds, day_of

__all__ = ["COUNTED_KEY", "UsageFilter", "count_command", "count_what_is_kept", "read_usage"]

log = get_logger(__name__)

COUNTED_KEY: Final = "metrics.counted"
"""The `settings` row saying that the commands from before this existed are in."""

WINDOWS: Final = (1, 7, 30)
"""The three spans the dashboard shows (F23 §4.5): today, a week and a month."""

_TIMED: Final = (
    "c.total_ms IS NOT NULL AND NOT EXISTS "
    "(SELECT 1 FROM actions a WHERE a.command_id = c.id AND a.confirmation <> 'none')"
)
"""A command nobody was asked about. A question that got no answer is recorded as
`denied`, so it is one that was asked."""


class UsageFilter(BaseModel):
    """What the dashboard may ask for."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    days: int = Field(default=30, ge=1, le=90)


class DayRow(BaseModel):
    """One day, whether or not anything happened on it."""

    kind: Literal["day"] = "day"
    day: str
    commands: int
    ok: int
    avg_total_ms: int | None
    tokens: int


class RouteRow(BaseModel):
    """The median time of one route, over the last `days` days."""

    kind: Literal["route"] = "route"
    days: int
    route: str
    median_ms: int
    commands: int
    """How many commands it was worked out from."""


class BudgetRow(BaseModel):
    kind: Literal["budget"] = "budget"
    tokens: int


def count_command(connection: Connection, command_id: str, zone: str) -> MetricsDay | None:
    """Add one finished command to its day, and return that day.

    The day is the one it was asked on, where the user is. None when there is no
    such command: it was forgotten while it ran.
    """
    found = connection.execute(
        "SELECT created_at, status FROM commands WHERE id = ?", (command_id,)
    ).fetchone()
    if found is None:
        return None
    day = day_of(datetime.fromisoformat(found[0]), zone)
    connection.execute(
        "INSERT INTO metrics_daily (day, commands, ok, avg_total_ms) VALUES (?, 1, ?, ?) "
        "ON CONFLICT (day) DO UPDATE SET commands = commands + 1, ok = ok + excluded.ok, "
        "avg_total_ms = coalesce(excluded.avg_total_ms, avg_total_ms)",
        (day, int(found[1] == "ok"), _average(connection, day, zone)),
    )
    return Store(connection).metrics.get(day)


def count_what_is_kept(connection: Connection, zone: str) -> int:
    """Count the commands from before anything counted them, once (F23 §4.9).

    Returns how many days were filled in.
    """
    store = Store(connection)
    if store.settings.value(COUNTED_KEY) is not None:
        return 0
    days: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for created_at, status in connection.execute("SELECT created_at, status FROM commands"):
        tally = days[day_of(datetime.fromisoformat(created_at), zone)]
        tally[0] += 1
        tally[1] += status == "ok"
    for day, (commands, ok) in days.items():
        connection.execute(
            "INSERT INTO metrics_daily (day, commands, ok, avg_total_ms) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (day) DO UPDATE SET commands = excluded.commands, ok = excluded.ok, "
            "avg_total_ms = excluded.avg_total_ms",
            (day, commands, ok, _average(connection, day, zone)),
        )
    store.settings.set_value(COUNTED_KEY, True)
    log.info("usage.counted_once", days=len(days))
    return len(days)


def read_usage(
    connection: Connection, wanted: UsageFilter, *, today: str, zone: str, budget: int
) -> list[dict[str, Any]]:
    """What the dashboard shows: each day, the medians, and the day's limit.

    Every day of the span is there, so that a gap reads as a day with nothing in
    it rather than as a shorter week.
    """
    last = date.fromisoformat(today)
    span = [(last - timedelta(days=back)).isoformat() for back in range(wanted.days)][::-1]
    kept = {row.day: row for row in Store(connection).metrics.since(span[0])}
    rows: list[BaseModel] = [_day_row(day, kept.get(day)) for day in span]
    for days in WINDOWS:
        if days <= wanted.days:
            rows.extend(_medians(connection, days, since=span[-days], zone=zone))
    rows.append(BudgetRow(tokens=budget))
    return [row.model_dump(mode="json") for row in rows]


def _day_row(day: str, kept: MetricsDay | None) -> DayRow:
    if kept is None:
        return DayRow(day=day, commands=0, ok=0, avg_total_ms=None, tokens=0)
    return DayRow(
        day=day,
        commands=kept.commands,
        ok=kept.ok,
        avg_total_ms=kept.avg_total_ms,
        tokens=kept.tokens or 0,
    )


def _medians(connection: Connection, days: int, *, since: str, zone: str) -> list[RouteRow]:
    times: dict[str, list[int]] = defaultdict(list)
    for route, total_ms in connection.execute(
        f"SELECT c.route, c.total_ms FROM commands c WHERE c.created_at >= ? AND {_TIMED}",
        (day_bounds(since, zone)[0],),
    ):
        times[route].append(total_ms)
    return [
        RouteRow(days=days, route=route, median_ms=round(median(each)), commands=len(each))
        for route, each in sorted(times.items())
    ]


def _average(connection: Connection, day: str, zone: str) -> int | None:
    found = connection.execute(
        "SELECT avg(c.total_ms) FROM commands c "
        f"WHERE c.created_at >= ? AND c.created_at < ? AND {_TIMED}",
        day_bounds(day, zone),
    ).fetchone()[0]
    return None if found is None else round(found)
