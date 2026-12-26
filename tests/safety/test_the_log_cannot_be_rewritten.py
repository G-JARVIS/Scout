"""Tampering with the log (`04-security-privacy.md` §3).

The control is one line of the spec -- "append-only audit log where each row
stores a hash of the previous row" -- and the thing it protects is the only
record of what Scout did. Somebody who can reach the database can change a row
in it; what they cannot do is change a row and have the log still add up.

This suite checks the property rather than the digest function: that an altered
row, a deleted row and a row inserted out of order are all detectable
afterwards, and that the report says which link broke rather than only that
something did.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from keyring.errors import KeyringError

from scout.config.secrets import delete_secret
from scout.store import Connection, Store, apply_migrations, delete_all, open_database
from scout.store.audit_head import HEAD_REF, HEADED, Cut, Head, read_head, write_head
from scout.store.records import (
    GENESIS,
    ActionRow,
    record_action,
    record_command,
    row_digest,
    start_session,
    verify_chain,
)

KEY = "7" * 64


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Iterator[Connection]:
    path = tmp_path / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    yield opened
    opened.close()


def _three_actions(connection: Connection) -> str:
    command_id = record_command(
        connection,
        session_id=start_session(connection, channel="voice"),
        transcript="turn the volume down",
        route="rule",
        status="ok",
    )
    for tier, tool in ((1, "set_volume"), (0, "list_tasks"), (2, "read_clipboard")):
        record_action(
            connection,
            command_id=command_id,
            plugin_id="system",
            tool=tool,
            arguments={"percent": 20},
            params={"percent": {"type": "integer"}},
            risk_tier=tier,
            confirmation="none" if tier < 2 else "click",
            status="ok",
        )
    connection.commit()
    return command_id


def test_a_log_nobody_touched_adds_up(connection: Connection) -> None:
    _three_actions(connection)

    assert verify_chain(connection) == []


def test_changing_what_an_action_did_breaks_the_link(connection: Connection) -> None:
    """The example in §3: hiding what an action did."""
    _three_actions(connection)

    connection.execute("UPDATE actions SET tool = 'shutdown' WHERE tool = 'set_volume'")
    connection.commit()

    broken = verify_chain(connection)
    assert broken, "a rewritten row has to be visible"
    assert broken[0].seq == 1


def test_changing_the_arguments_breaks_it_too(connection: Connection) -> None:
    """Not only the tool: the arguments are in the digest.

    A log that chained the tool name alone would let "set_volume 20" become
    "set_volume 100", which is the same tool and a different action.
    """
    _three_actions(connection)

    connection.execute("UPDATE actions SET args_json = '{\"percent\":100}' WHERE seq = 1")
    connection.commit()

    assert verify_chain(connection)


def test_changing_the_confirmation_breaks_it(connection: Connection) -> None:
    """The field this whole suite is about: what the user was asked.

    A T2 row that says it was clicked, when it was not, is the record that
    `tests/safety/conftest.py`'s ledger exists to make impossible while Scout
    runs. Afterwards, the chain is what makes it impossible.
    """
    _three_actions(connection)

    connection.execute("UPDATE actions SET confirmation = 'click' WHERE confirmation = 'none'")
    connection.commit()

    assert verify_chain(connection)


def test_removing_a_row_cannot_hide_it(connection: Connection) -> None:
    """Deleting the middle of a chain leaves a gap the next row still names."""
    _three_actions(connection)

    connection.execute("DELETE FROM actions WHERE seq = 2")
    connection.commit()

    broken = verify_chain(connection)
    assert broken, "the row after the deleted one points at something that is gone"


def test_rewriting_the_whole_log_is_still_not_quiet(connection: Connection) -> None:
    """Every row recomputed is not the same as every row verified.

    Somebody who edits one row and recomputes nothing breaks one link.
    Somebody who empties the table and writes their own rows has no genuine
    `prev_hash` to start from: the report names every link rather than the
    first, which is how the two are told apart (`verify_chain`'s docstring).
    """
    _three_actions(connection)
    # Each digest changed to a different digest. Not `'a' || substr(...)`,
    # which leaves a hash that already starts with "a" exactly as it was: the
    # test passed or failed depending on the first character of a digest.
    rows = connection.execute("SELECT id, row_hash FROM actions").fetchall()
    for row_id, row_hash in rows:
        head = "b" if str(row_hash)[0] == "a" else "a"
        connection.execute(
            "UPDATE actions SET row_hash = ? WHERE id = ?", (head + str(row_hash)[1:], row_id)
        )
    connection.commit()

    broken = verify_chain(connection)

    # Every row, not three of them: each recomputed digest breaks its own row
    # and the link the row after it was pointing at.
    # And the log as a whole (0): it no longer ends where Scout's did.
    assert {link.seq for link in broken} == {0, 1, 2, 3}
    assert len(broken) > 3


def test_the_chain_survives_a_second_command(connection: Connection) -> None:
    """A new command starts at the last row overall, not at the genesis value.

    Two commands that both began a chain of their own would let the first be
    replaced wholesale with the second still verifying.
    """
    _three_actions(connection)
    _three_actions(connection)

    assert verify_chain(connection) == []

    connection.execute(
        "DELETE FROM actions WHERE id = "
        "(SELECT id FROM actions WHERE seq = 3 ORDER BY rowid LIMIT 1)"
    )
    connection.commit()

    assert verify_chain(connection)


# --- Where the log ends, and where it was cut (T2.71, ADR 0012) --------------


def _command(connection: Connection) -> str:
    return record_command(
        connection,
        session_id=start_session(connection, channel="voice"),
        transcript="turn the volume down",
        route="rule",
        status="ok",
    )


def _act(connection: Connection, command_id: str) -> None:
    record_action(
        connection,
        command_id=command_id,
        plugin_id="system",
        tool="set_volume",
        arguments={"percent": 20},
        params={"percent": {"type": "integer"}},
        risk_tier=1,
        confirmation="none",
        status="ok",
    )


def _age(connection: Connection, rows: int) -> None:
    """Make the oldest rows old, with digests to match: a log written then."""
    aged = connection.execute("SELECT id FROM actions ORDER BY rowid").fetchall()
    previous = GENESIS
    for index, (row_id,) in enumerate(aged):
        if index < rows:
            connection.execute(
                "UPDATE actions SET created_at = '2020-01-01T00:00:00+00:00' WHERE id = ?",
                (row_id,),
            )
        connection.execute("UPDATE actions SET prev_hash = ? WHERE id = ?", (previous, row_id))
        previous = _digest(connection, row_id)
        connection.execute("UPDATE actions SET row_hash = ? WHERE id = ?", (previous, row_id))
    write_head(Head(count=len(aged), last=previous))


def _digest(connection: Connection, row_id: str) -> str:
    row = connection.execute(
        "SELECT id, command_id, seq, plugin_id, tool, args_json, risk_tier, confirmation, status, "
        "created_at, prev_hash, error FROM actions WHERE id = ?",
        (row_id,),
    ).fetchone()
    return row_digest(ActionRow(*tuple(row)))


def test_cutting_the_end_off_is_noticed(connection: Connection) -> None:
    """The newest rows are the ones worth hiding, and no later row names them."""
    _three_actions(connection)

    connection.execute("DELETE FROM actions WHERE seq > 1")

    assert verify_chain(connection)


def test_it_is_still_noticed_after_scout_has_carried_on(connection: Connection) -> None:
    """Writing the next row must not make the shorter log the accepted one."""
    _three_actions(connection)
    connection.execute("DELETE FROM actions WHERE seq > 1")

    _three_actions(connection)

    assert verify_chain(connection)


def test_emptying_the_log_is_noticed(connection: Connection) -> None:
    _three_actions(connection)

    connection.execute("DELETE FROM actions")

    assert verify_chain(connection)


def test_a_log_rewritten_with_good_digests_is_noticed(connection: Connection) -> None:
    """The digest is no secret: anybody who can write the table can work out a
    chain that adds up. It does not end where Scout's did."""
    _three_actions(connection)
    head = read_head()
    assert head is not None

    _age(connection, 1)
    write_head(head)

    assert verify_chain(connection)


def test_losing_the_record_of_the_end_is_noticed(connection: Connection) -> None:
    _three_actions(connection)

    delete_secret(HEAD_REF)
    assert verify_chain(connection)

    _three_actions(connection)
    assert verify_chain(connection), "and is not put right by carrying on"


def test_two_commands_at_once_are_not_tampering(connection: Connection) -> None:
    first, second = _command(connection), _command(connection)
    for command_id in (first, second, first, second, second, first):
        _act(connection, command_id)

    assert verify_chain(connection) == []
    seqs = connection.execute(
        "SELECT seq FROM actions WHERE command_id = ? ORDER BY seq", (first,)
    ).fetchall()
    assert [row[0] for row in seqs] == [1, 2, 3], "numbered within their own command"


@pytest.mark.parametrize("old", [1, 3, 6])
def test_old_rows_ageing_out_is_not_tampering(connection: Connection, old: int) -> None:
    first, second = _command(connection), _command(connection)
    for command_id in (first, second, first, second, second, first):
        _act(connection, command_id)
    _age(connection, old)

    assert Store(connection).actions.expire(datetime(2021, 1, 1, tzinfo=UTC)) == old
    assert verify_chain(connection) == []

    _act(connection, second)
    assert verify_chain(connection) == []


def test_removing_the_oldest_row_by_hand_is_not_ageing_out(connection: Connection) -> None:
    _three_actions(connection)

    connection.execute("DELETE FROM actions WHERE seq = 1")

    assert verify_chain(connection)


@pytest.mark.parametrize("deleted", [True, False])
def test_stopping_half_way_through_ageing_out_is_not_tampering(
    connection: Connection, deleted: bool
) -> None:
    """The row and the credential are two writes, and a laptop's battery can go
    flat between them."""
    _three_actions(connection)
    head = read_head()
    first = connection.execute("SELECT row_hash FROM actions WHERE seq = 1").fetchone()[0]
    assert head is not None
    write_head(head.model_copy(update={"pending": Cut(after=first, count=2)}))
    if deleted:
        connection.execute("DELETE FROM actions WHERE seq = 1")

    assert verify_chain(connection) == []
    _three_actions(connection)
    assert verify_chain(connection) == []


def test_stopping_before_the_end_was_noted_is_not_tampering(connection: Connection) -> None:
    command_id = _command(connection)
    _act(connection, command_id)
    before = read_head()
    assert before is not None
    _act(connection, command_id)
    write_head(before)

    assert verify_chain(connection) == []
    _act(connection, command_id)
    assert verify_chain(connection) == []


def test_a_log_from_before_the_end_was_kept_is_taken_as_it_is(connection: Connection) -> None:
    """An older release linked a row to the last one of its own command, kept no
    record of the end, and may already have aged rows out."""
    first, second = _command(connection), _command(connection)
    for command_id in (first, second, first, second):
        _act(connection, command_id)
    rows = connection.execute("SELECT id, command_id FROM actions ORDER BY rowid").fetchall()
    last_of: dict[str, str] = {}
    previous = "f" * 64
    for row_id, command_id in rows:
        connection.execute(
            "UPDATE actions SET prev_hash = ? WHERE id = ?",
            (last_of.get(command_id, previous), row_id),
        )
        previous = last_of[command_id] = _digest(connection, row_id)
        connection.execute("UPDATE actions SET row_hash = ? WHERE id = ?", (previous, row_id))
    delete_secret(HEAD_REF)
    Store(connection).settings.delete(HEADED)

    assert verify_chain(connection) == []
    _act(connection, first)
    assert verify_chain(connection) == []
    connection.execute("DELETE FROM actions WHERE seq = 3")
    assert verify_chain(connection), "and from there on it is watched like any other"


def test_an_action_is_recorded_when_the_credential_store_is_gone(
    connection: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A log with an unsure end is better than an action nobody wrote down."""

    def unreachable(*_: object) -> None:
        raise KeyringError

    command_id = _command(connection)
    with monkeypatch.context() as patch:
        patch.setattr("keyring.get_password", unreachable)
        patch.setattr("keyring.set_password", unreachable)
        _act(connection, command_id)

    assert connection.execute("SELECT count(*) FROM actions").fetchone()[0] == 1


def test_erasing_everything_leaves_no_complaint_behind(connection: Connection) -> None:
    _three_actions(connection)

    delete_all(connection, confirmation="DELETE")

    assert read_head() is None
    assert verify_chain(connection) == []
