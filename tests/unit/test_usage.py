"""Counting commands and reading the counts back (F23, T3.16)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from scout.store import Connection, apply_migrations, open_database
from scout.store.records import record_action, start_session
from scout.store.repositories import Store
from scout.store.usage import UsageFilter, count_command, count_what_is_kept, read_usage
from scout.when import day_bounds, day_of

KEY = "c" * 64
IST = "Asia/Kolkata"
NOON = "2026-12-27T06:30:00+00:00"


@pytest.fixture
def store(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    return opened


@pytest.fixture
def session(store: Connection) -> str:
    return start_session(store, channel="voice")


def a_command(
    store: Connection,
    session: str,
    *,
    at: str = NOON,
    status: str = "ok",
    ms: int | None = 1000,
    route: str = "rule",
    asked: str | None = None,
) -> str:
    command_id = str(uuid4())
    store.execute(
        "INSERT INTO commands (id, session_id, transcript, route, status, total_ms, created_at) "
        "VALUES (?, ?, 'the secret word', ?, ?, ?, ?)",
        (command_id, session, route, status, ms, at),
    )
    if asked is not None:
        record_action(
            store,
            command_id=command_id,
            plugin_id="files",
            tool="move_file",
            arguments={},
            params={},
            risk_tier=2,
            confirmation=asked,
            status="refused" if asked == "denied" else "ok",
        )
    return command_id


def usage(store: Connection, *, today: str = "2026-12-27", days: int = 30) -> list[dict[str, Any]]:
    return read_usage(store, UsageFilter(days=days), today=today, zone=IST, budget=5000)


def of(rows: Sequence[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    return [row for row in rows if row["kind"] == kind]


def test_ac1_ten_commands_of_which_eight_were_ok(store: Connection, session: str) -> None:
    for status in ["ok"] * 8 + ["failed", "refused"]:
        count_command(store, a_command(store, session, status=status), IST)

    today = of(usage(store), "day")[-1]
    assert (today["day"], today["commands"], today["ok"]) == ("2026-12-27", 10, 8)


def test_ac2_midnight_is_the_users_own(store: Connection, session: str) -> None:
    """18:29 and 18:31 in UTC are either side of midnight in India."""
    for at in ("2026-12-26T18:29:00+00:00", "2026-12-26T18:31:00+00:00"):
        count_command(store, a_command(store, session, at=at), IST)

    days = {row["day"]: row["commands"] for row in of(usage(store), "day")}
    assert (days["2026-12-26"], days["2026-12-27"]) == (1, 1)


@pytest.mark.parametrize("answer", ["click", "voice", "typed", "denied"])
def test_ac3_a_command_that_waited_is_counted_and_not_timed(
    store: Connection, session: str, answer: str
) -> None:
    count_command(store, a_command(store, session, ms=1000), IST)
    day = count_command(store, a_command(store, session, ms=90_000, asked=answer), IST)

    assert day is not None
    assert (day.commands, day.avg_total_ms) == (2, 1000)
    assert of(usage(store), "route")[0] == {
        "kind": "route",
        "days": 1,
        "route": "rule",
        "median_ms": 1000,
        "commands": 1,
    }


def test_one_slow_command_does_not_move_the_median(store: Connection, session: str) -> None:
    for ms in (900, 1000, 60_000):
        count_command(store, a_command(store, session, ms=ms), IST)

    assert of(usage(store), "day")[-1]["avg_total_ms"] == 20_633
    assert {row["median_ms"] for row in of(usage(store), "route")} == {1000}


def test_each_route_has_a_median_of_its_own(store: Connection, session: str) -> None:
    a_command(store, session, ms=1000)
    a_command(store, session, ms=4000, route="llm")
    a_command(store, session, ms=8000, route="llm", at="2026-12-23T06:30:00+00:00")

    found = {(row["days"], row["route"]): row["median_ms"] for row in of(usage(store), "route")}
    assert found[1, "rule"] == 1000
    assert (found[1, "llm"], found[7, "llm"]) == (4000, 6000)


def test_ac5_an_old_day_keeps_its_counts_and_claims_no_median(
    store: Connection, session: str
) -> None:
    count_command(store, a_command(store, session, at="2026-12-10T06:30:00+00:00"), IST)
    store.execute("DELETE FROM commands")

    rows = usage(store)
    old = next(row for row in of(rows, "day") if row["day"] == "2026-12-10")
    assert (old["commands"], old["ok"]) == (1, 1)
    assert of(rows, "route") == []


def test_ac6_the_tokens_of_the_day_and_the_limit_in_force(store: Connection) -> None:
    Store(store).metrics.add_tokens("2026-12-27", 1200)

    rows = usage(store)
    assert of(rows, "day")[-1]["tokens"] == 1200
    assert of(rows, "budget") == [{"kind": "budget", "tokens": 5000}]


def test_ac7_with_nothing_counted_every_day_is_there_and_empty(store: Connection) -> None:
    days = of(usage(store), "day")
    assert len(days) == 30
    assert not any(row["commands"] for row in days)
    assert days[0]["day"] == "2026-11-28"


def test_what_was_there_before_is_counted_once(store: Connection, session: str) -> None:
    """§4.9, and the tokens already counted stay."""
    Store(store).metrics.add_tokens("2026-12-27", 70)
    for status in ("ok", "failed"):
        a_command(store, session, status=status)

    assert count_what_is_kept(store, IST) == 1
    a_command(store, session)
    assert count_what_is_kept(store, IST) == 0

    today = of(usage(store), "day")[-1]
    assert (today["commands"], today["ok"], today["tokens"]) == (2, 1, 70)


def test_a_command_that_was_forgotten_while_it_ran_is_not_counted(store: Connection) -> None:
    assert count_command(store, str(uuid4()), IST) is None
    assert not any(row["commands"] for row in of(usage(store), "day"))


def test_nothing_that_was_said_is_in_the_numbers(store: Connection, session: str) -> None:
    count_command(store, a_command(store, session, asked="click"), IST)

    text = json.dumps(usage(store))
    assert "secret" not in text
    assert "files" not in text


@pytest.mark.parametrize("wanted", [{"days": 0}, {"days": 91}, {"days": "30"}, {"since": "x"}])
def test_the_dashboard_may_ask_only_for_a_span_of_days(wanted: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="validation error"):
        UsageFilter.model_validate(wanted)


def test_a_day_where_the_user_is() -> None:
    start, end = day_bounds("2026-12-27", IST)
    assert (start, end) == ("2026-12-26T18:30:00+00:00", "2026-12-27T18:30:00+00:00")
    assert day_of(datetime.fromisoformat(start), IST) == "2026-12-27"
    assert day_bounds("2026-12-27", "Nowhere/Real") == (start, end)
