"""Reading the audit log back, and which of its rows can be undone (T3.2, T3.3).

`F17-action-log-and-undo.md` §8 and ADR 0013. The store half: what a page of the
log holds, what a filter leaves out, and what the chain says about an undo.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

from scout.store import Connection, apply_migrations, open_database
from scout.store.action_log import (
    CannotUndoError,
    LogFilter,
    LogQueryError,
    check_log,
    read_page,
    to_undo,
)
from scout.store.records import record_action, record_command, start_session, verify_chain

KEY = "a" * 64
VOLUME = {"percent": {"type": "integer"}}
INDIA = "Asia/Kolkata"


@pytest.fixture
def store(tmp_path: Path, credential_store: object) -> Iterator[Connection]:
    path = tmp_path / "scout.db"
    connection = open_database(path, KEY)
    apply_migrations(connection, path)
    yield connection
    connection.close()


@pytest.fixture
def command_id(store: Connection) -> str:
    return record_command(
        store,
        session_id=start_session(store, channel="voice"),
        transcript="volume thirty",
        route="rule",
        status="ok",
    )


def act(store: Connection, command_id: str, **changes: Any) -> str:
    """One volume change, or whatever `changes` makes of it."""
    row: dict[str, Any] = {
        "plugin_id": "system",
        "tool": "set_volume",
        "arguments": {"percent": 30},
        "params": VOLUME,
        "risk_tier": 1,
        "confirmation": "none",
        "status": "ok",
        "undo": {"percent": 50},
        **changes,
    }
    return record_action(store, command_id=command_id, **row).id


def ids(page: Any) -> list[str]:
    return [str(row.action_id) for row in page.rows]


# AC1: the pages


def test_ac1_the_newest_fifty_come_first_and_the_rest_on_asking(
    store: Connection, command_id: str
) -> None:
    written = [act(store, command_id) for _ in range(60)]

    first = read_page(store, LogFilter(), zone=INDIA)
    second = read_page(store, LogFilter(), zone=INDIA, cursor=first.next_cursor)

    assert ids(first) == written[:9:-1]
    assert ids(second) == written[9::-1]
    assert second.next_cursor is None


def test_ac1_an_action_written_between_two_pages_repeats_nothing(
    store: Connection, command_id: str
) -> None:
    """Scout goes on working while the log is being read."""
    written = [act(store, command_id) for _ in range(4)]
    first = read_page(store, LogFilter(), zone=INDIA, limit=2)

    act(store, command_id)
    second = read_page(store, LogFilter(), zone=INDIA, limit=2, cursor=first.next_cursor)

    assert ids(first) + ids(second) == written[::-1]


@pytest.mark.parametrize("cursor", ["", "abc", "-1", "1; DROP TABLE actions", "9" * 40])
def test_a_cursor_that_is_not_one_is_refused(store: Connection, cursor: str) -> None:
    with pytest.raises(LogQueryError):
        read_page(store, LogFilter(), zone=INDIA, cursor=cursor)


# AC2: what a row says


def test_ac2_each_row_shows_its_tier_confirmation_and_outcome(
    store: Connection, command_id: str
) -> None:
    act(store, command_id)
    act(store, command_id, status="failed", error="no_device", undo=None)
    act(store, command_id, tool="shutdown", risk_tier=3, status="refused", undo=None)
    act(store, command_id, risk_tier=2, confirmation="denied", status="refused", undo=None)

    rows = read_page(store, LogFilter(), zone=INDIA).rows[::-1]

    assert [(r.risk_tier, r.confirmation, r.status, r.error) for r in rows] == [
        (1, "none", "ok", None),
        (1, "none", "failed", "no_device"),
        (3, "none", "refused", None),
        (2, "denied", "refused", None),
    ]


def test_filters_leave_out_everything_else(store: Connection, command_id: str) -> None:
    ran = act(store, command_id)
    failed = act(store, command_id, status="failed", undo=None)
    opened = act(store, command_id, plugin_id="apps", tool="open_app", undo=None)

    def found(**fields: Any) -> list[str]:
        return ids(read_page(store, LogFilter(**fields), zone=INDIA))

    assert found(status="failed") == [failed]
    assert found(plugin_id="apps") == [opened]
    assert found(plugin_id="system", status="ok") == [ran]


def test_a_day_is_a_day_where_the_user_is(store: Connection, command_id: str) -> None:
    """Half past midnight in India is still the day before in UTC."""
    late = act(store, command_id)
    early = act(store, command_id)
    for action_id, moment in (
        (late, "2026-12-25T18:29:59.999999+00:00"),
        (early, "2026-12-25T18:30:00+00:00"),
    ):
        store.execute("UPDATE actions SET created_at = ? WHERE id = ?", (moment, action_id))

    assert ids(read_page(store, LogFilter(day="2026-12-25"), zone=INDIA)) == [late]
    assert ids(read_page(store, LogFilter(day="2026-12-26"), zone=INDIA)) == [early]


# AC3: nothing that should not leave


def test_ac3_a_row_carries_masked_arguments_and_no_undo_data(
    store: Connection, command_id: str
) -> None:
    act(
        store,
        command_id,
        arguments={"text": "my pin is 4821"},
        params={"text": {"type": "string", "sensitive": True}},
        undo={"text": "the words that were there"},
    )

    sent = read_page(store, LogFilter(), zone=INDIA).rows[0].model_dump_json()

    assert json.loads(sent)["args"] == {"text": "***"}
    assert json.loads(sent)["undoable"] is True
    assert "the words that were there" not in sent


# AC6: what may be undone


def test_an_action_with_undo_data_may_be_undone(store: Connection, command_id: str) -> None:
    action = to_undo(store, UUID(act(store, command_id)))

    assert (action.plugin_id, action.tool, action.undo_json) == (
        "system",
        "set_volume",
        {"percent": 50},
    )


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({"undo": None}, id="no undo data"),
        pytest.param({"status": "failed"}, id="it failed"),
        pytest.param({"status": "refused"}, id="it was refused"),
        pytest.param({"undoes": str(uuid4())}, id="it is itself an undo"),
    ],
)
def test_ac6_what_cannot_be_undone_is_not_offered_and_is_refused(
    store: Connection, command_id: str, changes: dict[str, Any]
) -> None:
    action_id = act(store, command_id, **changes)

    assert read_page(store, LogFilter(), zone=INDIA).rows[0].undoable is False
    with pytest.raises(CannotUndoError):
        to_undo(store, UUID(action_id))


def test_ac6_an_action_is_undone_once(store: Connection, command_id: str) -> None:
    first = act(store, command_id)
    act(store, command_id, arguments={"percent": 50}, undoes=first)

    row = read_page(store, LogFilter(), zone=INDIA).rows[1]

    assert (row.status, row.undoable) == ("undone", False)
    assert ids(read_page(store, LogFilter(status="undone"), zone=INDIA)) == [first]
    assert first not in ids(read_page(store, LogFilter(status="ok"), zone=INDIA))
    with pytest.raises(CannotUndoError):
        to_undo(store, UUID(first))


def test_an_undo_that_failed_can_be_tried_again(store: Connection, command_id: str) -> None:
    """ADR 0013: it took nothing back."""
    first = act(store, command_id)
    act(store, command_id, undoes=first, status="failed", undo=None)

    assert read_page(store, LogFilter(), zone=INDIA).rows[1].undoable is True
    assert to_undo(store, UUID(first)).id == first


def test_an_action_nobody_recorded_cannot_be_undone(store: Connection) -> None:
    with pytest.raises(CannotUndoError):
        to_undo(store, uuid4())


# ADR 0013: the link is in the chain


def test_a_row_without_a_link_has_the_digest_it_always_had(
    store: Connection, command_id: str
) -> None:
    """Every log written before the column existed still has to add up. Worked
    out here from ADR 0009's list and not by the code under test."""
    act(store, command_id)
    row = store.execute(
        "SELECT args_json, command_id, confirmation, created_at, error, id, plugin_id, "
        "prev_hash, risk_tier, seq, status, tool, row_hash FROM actions"
    ).fetchone()
    columns = (
        "args_json,command_id,confirmation,created_at,error,id,plugin_id,"
        "prev_hash,risk_tier,seq,status,tool"
    )
    canonical = json.dumps(
        dict(zip(columns.split(","), tuple(row)[:-1], strict=True)),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )

    assert hashlib.sha256(canonical.encode()).hexdigest() == row[-1]


@pytest.mark.parametrize("forged", [None, "somebody-elses-action"])
def test_the_link_cannot_be_changed_or_removed(
    store: Connection, command_id: str, forged: str | None
) -> None:
    undoing = act(store, command_id, undoes=act(store, command_id))
    assert verify_chain(store) == []

    store.execute("UPDATE actions SET undoes = ? WHERE id = ?", (forged, undoing))

    assert [link.action_id for link in verify_chain(store)] == [undoing]


def test_a_link_cannot_be_added_to_a_row_that_had_none(store: Connection, command_id: str) -> None:
    first, second = act(store, command_id), act(store, command_id)

    store.execute("UPDATE actions SET undoes = ? WHERE id = ?", (first, second))

    assert verify_chain(store)


# AC8: the check


def test_ac8_an_honest_log_adds_up(store: Connection, command_id: str) -> None:
    for _ in range(3):
        act(store, command_id)

    checked = check_log(store)

    assert (checked.checked, checked.ok, checked.problems) == (3, True, ())


def test_ac8_an_altered_row_is_named_first(store: Connection, command_id: str) -> None:
    written = [act(store, command_id) for _ in range(3)]
    store.execute("UPDATE actions SET tool = 'lock' WHERE id = ?", (written[1],))

    checked = check_log(store)

    assert not checked.ok
    assert str(checked.problems[0].action_id) == written[1]


def test_ac8_a_log_with_its_end_removed_names_no_row(store: Connection, command_id: str) -> None:
    written = [act(store, command_id) for _ in range(3)]
    store.execute("DELETE FROM actions WHERE id = ?", (written[-1],))

    checked = check_log(store)

    assert checked.checked == 2
    assert not checked.ok
    assert [problem.action_id for problem in checked.problems] == [None]


def test_a_log_rewritten_wholesale_still_fits_in_a_frame(
    store: Connection, command_id: str
) -> None:
    for _ in range(80):
        act(store, command_id)
    store.execute("UPDATE actions SET tool = 'lock'")

    assert len(check_log(store).problems) == 50
