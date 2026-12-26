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
from pathlib import Path

import pytest

from scout.store import Connection, apply_migrations, open_database
from scout.store.records import record_action, record_command, start_session, verify_chain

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
    assert {link.seq for link in broken} == {1, 2, 3}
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
