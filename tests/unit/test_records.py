"""Tests for what Scout writes down (T1.29).

The interesting half is the audit log, because it is the only table with a
promise attached: `06-data-model.md` calls it append-only and tamper-evident,
and ADR 0009 says exactly what that means. A chain nobody has tried to break is
a chain nobody has tested, so several of these alter a row and check that the
verification notices.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import get_args

import pytest

from scout.ipc.protocol import Route
from scout.store import Connection, Store, apply_migrations, open_database
from scout.store.records import (
    GENESIS,
    MASK,
    mask_arguments,
    record_action,
    record_command,
    record_message,
    row_digest,
    start_session,
    verify_chain,
)

KEY = "a" * 64

DICTATION_PARAMS = {"text": {"type": "string", "maxLength": 2000, "sensitive": True}}
VOLUME_PARAMS = {"percent": {"type": "integer"}}


@pytest.fixture
def store(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "data" / "scout.db"
    connection = open_database(path, KEY)
    apply_migrations(connection, path)
    return connection


def a_command(store: Connection) -> str:
    session_id = start_session(store, channel="voice")
    return record_command(
        store, session_id=session_id, transcript="set the volume to 30", route="rule", status="ok"
    )


# The rows


def test_a_session_and_a_command_are_recorded(store: Connection) -> None:
    session_id = start_session(store, channel="voice")

    command_id = record_command(
        store,
        session_id=session_id,
        transcript="open chrome",
        route="rule",
        status="ok",
        intent="apps.open_app",
        stt_ms=620,
        total_ms=980,
    )

    row = store.execute(
        "SELECT transcript, route, intent, status, stt_ms, total_ms FROM commands WHERE id = ?",
        (command_id,),
    ).fetchone()
    assert tuple(row) == ("open chrome", "rule", "apps.open_app", "ok", 620, 980)


@pytest.mark.parametrize("route", get_args(Route))
def test_a_command_from_every_route_can_be_read_back(store: Connection, route: str) -> None:
    """A click was written and then refused on the way out, from T2.43 to T3.13."""
    record_command(
        store,
        command_id="11111111-1111-4111-8111-111111111111",
        session_id=start_session(store, channel="voice"),
        transcript="panel: a click",
        route=route,
        intent=None,
        status="ok",
    )
    assert [each.route for each in Store(store).commands.all()] == [route]


def test_a_message_records_whether_it_was_untrusted(store: Connection) -> None:
    """The column exists so a turn that read a web page can be told apart
    later from one the user typed."""
    session_id = start_session(store, channel="voice")

    record_message(
        store, session_id=session_id, role="tool", content="a web page said so", is_untrusted=True
    )

    assert store.execute("SELECT is_untrusted FROM messages").fetchone()[0] == 1


def test_a_cancelled_command_is_still_recorded(store: Connection) -> None:
    """A request that was stopped is a request that happened."""
    session_id = start_session(store, channel="voice")

    record_command(
        store, session_id=session_id, transcript="shut down", route="rule", status="cancelled"
    )

    assert store.execute("SELECT status FROM commands").fetchone()[0] == "cancelled"


# Masking (ADR 0009)


def test_a_sensitive_argument_is_masked_in_the_log(store: Connection) -> None:
    """Dictation types whatever was said, and what was said may be a password."""
    command_id = a_command(store)

    record_action(
        store,
        command_id=command_id,
        plugin_id="dictation",
        tool="type_text",
        arguments={"text": "my banking password is hunter2"},
        params=DICTATION_PARAMS,
        risk_tier=2,
        confirmation="click",
        status="ok",
    )

    stored = store.execute("SELECT args_json FROM actions").fetchone()[0]
    assert "hunter2" not in stored
    assert json.loads(stored) == {"text": MASK}


def test_an_ordinary_argument_is_written_as_it_was(store: Connection) -> None:
    """An audit log of asterisks cannot answer "what did it actually do"."""
    command_id = a_command(store)

    record_action(
        store,
        command_id=command_id,
        plugin_id="system",
        tool="set_volume",
        arguments={"percent": 30},
        params=VOLUME_PARAMS,
        risk_tier=2,
        confirmation="voice",
        status="ok",
    )

    assert json.loads(store.execute("SELECT args_json FROM actions").fetchone()[0]) == {
        "percent": 30
    }


def test_masking_does_not_touch_the_arguments_the_tool_was_given() -> None:
    """Only what is written down is masked; the call itself needs the value."""
    arguments = {"text": "hunter2"}

    masked = mask_arguments(arguments, DICTATION_PARAMS)

    assert arguments == {"text": "hunter2"}
    assert masked == {"text": MASK}


def test_an_argument_with_no_declaration_is_not_assumed_safe() -> None:
    """It is also not assumed sensitive: an undeclared argument cannot reach a
    tool at all, because the schema refuses it first."""
    masked = mask_arguments({"unexpected": "value"}, VOLUME_PARAMS)

    assert masked == {"unexpected": "value"}


# The chain


def test_the_first_action_starts_the_chain(store: Connection) -> None:
    command_id = a_command(store)

    row = record_action(
        store,
        command_id=command_id,
        plugin_id="system",
        tool="set_volume",
        arguments={"percent": 30},
        params=VOLUME_PARAMS,
        risk_tier=2,
        confirmation="voice",
        status="ok",
    )

    assert row.prev_hash == GENESIS
    assert row.seq == 1


def test_each_action_points_at_the_one_before(store: Connection) -> None:
    command_id = a_command(store)
    first = record_action(
        store,
        command_id=command_id,
        plugin_id="system",
        tool="set_volume",
        arguments={"percent": 30},
        params=VOLUME_PARAMS,
        risk_tier=2,
        confirmation="voice",
        status="ok",
    )

    second = record_action(
        store,
        command_id=command_id,
        plugin_id="system",
        tool="set_volume",
        arguments={"percent": 40},
        params=VOLUME_PARAMS,
        risk_tier=2,
        confirmation="voice",
        status="ok",
    )

    assert second.seq == 2
    assert second.prev_hash == row_digest(first)


def test_a_healthy_chain_verifies(store: Connection) -> None:
    command_id = a_command(store)
    for percent in (10, 20, 30):
        record_action(
            store,
            command_id=command_id,
            plugin_id="system",
            tool="set_volume",
            arguments={"percent": percent},
            params=VOLUME_PARAMS,
            risk_tier=2,
            confirmation="voice",
            status="ok",
        )

    assert verify_chain(store) == []


def test_an_altered_argument_breaks_the_chain(store: Connection) -> None:
    """The point of the whole table: somebody who edits the database to hide
    what Scout did leaves a mark."""
    command_id = a_command(store)
    record_action(
        store,
        command_id=command_id,
        plugin_id="system",
        tool="shutdown",
        arguments={"delay_seconds": 0},
        params={"delay_seconds": {"type": "integer"}},
        risk_tier=3,
        confirmation="typed",
        status="ok",
    )

    store.execute("UPDATE actions SET args_json = ?", ('{"delay_seconds":600}',))

    broken = verify_chain(store)
    assert len(broken) == 1
    assert broken[0].problem == "this row was changed after it was written"


def test_a_deleted_row_breaks_the_chain(store: Connection) -> None:
    """Append-only means a removal is visible too, not only an edit."""
    command_id = a_command(store)
    for percent in (10, 20, 30):
        record_action(
            store,
            command_id=command_id,
            plugin_id="system",
            tool="set_volume",
            arguments={"percent": percent},
            params=VOLUME_PARAMS,
            risk_tier=2,
            confirmation="voice",
            status="ok",
        )

    store.execute("DELETE FROM actions WHERE seq = 2")

    assert verify_chain(store) != []


def test_every_broken_link_is_reported_not_only_the_first(store: Connection) -> None:
    """A report that stops at the first problem cannot tell a single altered
    row from a log that was rewritten wholesale."""
    command_id = a_command(store)
    for percent in (10, 20):
        record_action(
            store,
            command_id=command_id,
            plugin_id="system",
            tool="set_volume",
            arguments={"percent": percent},
            params=VOLUME_PARAMS,
            risk_tier=2,
            confirmation="voice",
            status="ok",
        )

    store.execute("UPDATE actions SET risk_tier = 0")

    assert len(verify_chain(store)) >= 2


def test_the_digest_covers_the_confirmation_that_was_given(store: Connection) -> None:
    """Changing a T3's record from "typed" to "none" is exactly the edit this
    chain exists to catch."""
    command_id = a_command(store)
    record_action(
        store,
        command_id=command_id,
        plugin_id="system",
        tool="shutdown",
        arguments={"delay_seconds": 0},
        params={"delay_seconds": {"type": "integer"}},
        risk_tier=3,
        confirmation="typed",
        status="ok",
    )

    store.execute("UPDATE actions SET confirmation = 'none'")

    assert verify_chain(store) != []


def test_undo_data_is_not_part_of_the_digest(store: Connection) -> None:
    """ADR 0009: it is written for the undo feature and may be rewritten; what
    the chain attests is that the action happened and how it was confirmed."""
    command_id = a_command(store)
    record_action(
        store,
        command_id=command_id,
        plugin_id="system",
        tool="set_volume",
        arguments={"percent": 30},
        params=VOLUME_PARAMS,
        risk_tier=2,
        confirmation="voice",
        status="ok",
        undo={"percent": 20},
    )

    store.execute("UPDATE actions SET undo_json = ?", ('{"percent":15}',))

    assert verify_chain(store) == []


def test_a_refused_call_is_recorded_too(store: Connection) -> None:
    """The Guard refusing something is a fact about what Scout did, and the
    audit log is where "it would not do that" is written down."""
    command_id = a_command(store)

    record_action(
        store,
        command_id=command_id,
        plugin_id="system",
        tool="shutdown",
        arguments={"delay_seconds": 0},
        params={"delay_seconds": {"type": "integer"}},
        risk_tier=4,
        confirmation="denied",
        status="refused",
        error="tier 4 is refused",
    )

    assert tuple(store.execute("SELECT status, error FROM actions").fetchone()) == (
        "refused",
        "tier 4 is refused",
    )
