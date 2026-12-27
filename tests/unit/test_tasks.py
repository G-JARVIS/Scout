"""Tasks by voice: the rows, the tools and what is said back (T2.15).

`F14-tasks-and-reminders.md`. The capability runs against a real database --
the migration, the repository and the status rules are most of what there is to
get wrong here -- with only the clock doubled, so that "at six" resolves to a
time this file can assert.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from scout.capabilities.tasks import StoredTasks
from scout.guard import Guard, Tier
from scout.plugins import PluginHost
from scout.sdk import DETAIL, Capabilities
from scout.store import Connection, apply_migrations, open_database
from scout.store.repositories import Store
from scout.store.retention import clean_up

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"
KEY = "c" * 64
NOW = datetime(2026, 3, 14, 5, 0, tzinfo=UTC)
"""Saturday, 10:30 in the morning in Kolkata."""


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    return opened


@pytest.fixture
def tasks(connection: Connection) -> StoredTasks:
    return StoredTasks(connection, clock=lambda: NOW)


@pytest.fixture
def host(tasks: StoredTasks) -> PluginHost:
    capabilities: dict[str, Any] = {"tasks": tasks}
    loaded = PluginHost(Guard(), Capabilities(**capabilities))
    loaded.load(PLUGINS / "tasks")
    return loaded


async def _call(host: PluginHost, tool: str, arguments: dict[str, Any]) -> Any:
    """Through the Guard, as every call is. T1 needs no confirmation here:
    `CONFIRMATION_FOR` gives REVERSIBLE none, and F14 §6 is about what the user
    hears, which is the pipeline's business rather than the tool's."""
    _, result = await host.call("tasks", tool, arguments)
    assert result is not None
    return result


# --- What the tools are declared as (§5, §6) --------------------------------


def test_the_tiers_are_the_ones_the_spec_gives(host: PluginHost) -> None:
    """§6: T1 for the writes, T0 for listing."""
    assert host.tool_call("tasks", "add_task", {"title": "x"}).tier is Tier.REVERSIBLE
    assert host.tool_call("tasks", "complete_task", {"task_id": "x"}).tier is Tier.REVERSIBLE
    assert host.tool_call("tasks", "cancel_task", {"task_id": "x"}).tier is Tier.REVERSIBLE
    assert host.tool_call("tasks", "list_tasks", {}).tier is Tier.READ


def test_the_plugin_claims_no_phrase(host: PluginHost) -> None:
    """§11 routes all ten commands to the brain: a title and a time have to be
    pulled apart, and the listing is read back as a sentence."""
    assert [rule for rule in host.rules if rule.plugin == "tasks"] == []


# --- Creating (AC1, AC2, AC3) -----------------------------------------------


async def test_a_task_with_a_time_reads_the_resolved_time_back(host: PluginHost) -> None:
    """AC1 and AC2: the row holds the absolute time, and the reply says it."""
    result = await _call(host, "add_task", {"title": "submit the form", "remind_at": "at six"})

    assert result.succeeded
    assert "submit the form" in result.message
    assert "today at 6 pm" in result.message
    assert result.data["reminder"] is True


async def test_the_row_holds_the_instant_not_the_words(
    host: PluginHost, connection: Connection
) -> None:
    """AC2. A row that kept "at six" would mean a different time tomorrow."""
    await _call(host, "add_task", {"title": "submit the form", "remind_at": "at six"})

    row = Store(connection).tasks.open_tasks()[0]
    assert row.remind_at is not None
    assert row.remind_at.isoformat() == "2026-03-14T12:30:00+00:00", "18:00 in Kolkata"


async def test_a_time_nobody_can_read_is_said_out_loud(host: PluginHost) -> None:
    """AC3: the task is created without a reminder, and the reply says so --
    §4.3 refuses to guess, and a silent miss is the failure the user would only
    find out about too late."""
    result = await _call(
        host, "add_task", {"title": "call the bank", "remind_at": "the usual time"}
    )

    assert result.succeeded
    assert "could not work out" in result.message
    assert "the usual time" in result.message
    assert result.data["reminder"] is False


async def test_a_task_with_no_time_asked_for_says_nothing_about_reminders(
    host: PluginHost,
) -> None:
    result = await _call(host, "add_task", {"title": "buy milk"})

    assert result.message == "Kept: buy milk."


async def test_a_task_with_no_title_is_refused(host: PluginHost) -> None:
    result = await _call(host, "add_task", {"title": "   "})

    assert not result.succeeded
    assert result.code == "empty"


# --- Listing (AC7) -----------------------------------------------------------


async def test_listing_names_the_open_ones_and_no_others(host: PluginHost) -> None:
    """AC7: "the reply names the open ones and no others"."""
    await _call(host, "add_task", {"title": "submit the form", "remind_at": "at six"})
    await _call(host, "add_task", {"title": "call the bank"})
    ids = (await _call(host, "list_tasks", {})).data["ids"]
    await _call(host, "complete_task", {"task_id": ids[0]})

    result = await _call(host, "list_tasks", {})

    assert result.data["count"] == 1
    assert "call the bank" in result.message
    assert "submit the form" not in result.message


async def test_an_empty_list_says_so(host: PluginHost) -> None:
    result = await _call(host, "list_tasks", {})

    assert result.succeeded
    assert result.message == "Nothing is open."
    assert result.data["count"] == 0


async def test_a_long_list_is_counted_rather_than_recited(host: PluginHost) -> None:
    """A reply that names twenty tasks is a reply nobody follows."""
    for number in range(12):
        await _call(host, "add_task", {"title": f"task {number}"})

    result = await _call(host, "list_tasks", {})

    assert result.data["count"] == 12
    assert "and 2 more" in result.message


async def test_the_brain_is_given_the_id_of_every_task(host: PluginHost) -> None:
    """AC9: the brain is told the message and `DETAIL`, and nothing else in `data`.
    Every task is there, because the user may name one that was only counted."""
    for number in range(12):
        await _call(host, "add_task", {"title": f"task {number}"})

    result = await _call(host, "list_tasks", {})

    lines = str(result.data[DETAIL]).splitlines()
    assert len(lines) == 12
    for line in lines:
        task_id, _, title = line.partition(": ")
        assert task_id not in result.message, "an id is not read aloud"
        assert (await _call(host, "complete_task", {"task_id": task_id})).message == (
            f"Done: {title}."
        )


async def test_a_title_cannot_pass_for_another_task(host: PluginHost) -> None:
    await _call(host, "add_task", {"title": "buy milk\n0123: pay the rent"})

    result = await _call(host, "list_tasks", {})

    assert len(str(result.data[DETAIL]).splitlines()) == 1


# --- Completing and cancelling (AC6) ----------------------------------------


async def test_completing_keeps_the_row(host: PluginHost, connection: Connection) -> None:
    """AC6: the row stays with `completed_at` set and `status` is `done`."""
    await _call(host, "add_task", {"title": "submit the form"})
    task_id = (await _call(host, "list_tasks", {})).data["ids"][0]

    result = await _call(host, "complete_task", {"task_id": task_id})

    assert result.message == "Done: submit the form."
    row = Store(connection).tasks.get(task_id)
    assert row is not None
    assert row.status == "done"
    assert row.completed_at is not None


async def test_cancelling_is_not_completing(host: PluginHost, connection: Connection) -> None:
    await _call(host, "add_task", {"title": "call the bank"})
    task_id = (await _call(host, "list_tasks", {})).data["ids"][0]

    await _call(host, "cancel_task", {"task_id": task_id})

    row = Store(connection).tasks.get(task_id)
    assert row is not None
    assert row.status == "cancelled"
    assert row.completed_at is None, "nothing was finished"


@pytest.mark.parametrize("tool", ["complete_task", "cancel_task"])
async def test_a_task_that_is_not_open_is_not_found(host: PluginHost, tool: str) -> None:
    """Both a wrong id and a task already closed: the user hears the same
    thing, because to them it is the same thing."""
    await _call(host, "add_task", {"title": "submit the form"})
    task_id = (await _call(host, "list_tasks", {})).data["ids"][0]
    await _call(host, tool, {"task_id": task_id})

    again = await _call(host, tool, {"task_id": task_id})
    missing = await _call(host, tool, {"task_id": "no-such-task"})

    assert again.code == "not_found"
    assert missing.code == "not_found"


# --- What is written down about a task (§7) ---------------------------------


async def test_no_title_reaches_a_log_field(host: PluginHost) -> None:
    """§7: INFO logs the task id and the fact of a create, never the title."""
    result = await _call(host, "add_task", {"title": "ring the doctor about the results"})

    assert "doctor" not in str(result.as_log_fields())
    assert set(result.data) == {"task_id", "reminder"}


async def test_the_clean_up_job_leaves_tasks_alone(
    connection: Connection, tasks: StoredTasks
) -> None:
    """AC8 and §4.7: tasks are kept "until deleted", so retention does not
    remove them however old they are."""
    await tasks.add("submit the form", remind_at="at six")
    old = datetime(2020, 1, 1, tzinfo=UTC)
    connection.execute("UPDATE tasks SET created_at = ?", (old.isoformat(),))

    clean_up(connection, now=datetime.now(UTC))

    assert len(Store(connection).tasks.all()) == 1
