"""Retention removes exactly what the spec says, and nothing else (T2.1).

The windows come from `06-data-model.md` §2. The tests that matter are the ones
on either side of a boundary: a row one day inside the window has to survive,
because a clean-up that is a little too keen is indistinguishable from data
loss, and the user has no second copy.
"""

from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from scout.store import apply_migrations, open_database
from scout.store.models import Command, Memory, Message, MetricsDay, Session, Task
from scout.store.records import record_action
from scout.store.repositories import Store
from scout.store.retention import (
    RetentionJob,
    Windows,
    clean_up,
    empty_cache,
    windows_from_settings,
)

KEY = "c" * 64
NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
PARAMS = {"percent": {"type": "integer"}}


@pytest.fixture
def store(tmp_path: Path, credential_store: object) -> Store:
    path = tmp_path / "data" / "scout.db"
    connection = open_database(path, KEY)
    apply_migrations(connection, path)
    return Store(connection)


def a_conversation(store: Store, *, age_days: float, identifier: str) -> Command:
    """A session, a message and a command, all the given age."""
    when = NOW - timedelta(days=age_days)
    store.sessions.add(Session(id=f"s{identifier}", channel="voice", started_at=when))
    store.messages.add(
        Message(
            id=f"m{identifier}",
            session_id=f"s{identifier}",
            role="user",
            content="volume 30",
            created_at=when,
        )
    )
    return store.commands.add(
        Command(
            id=identifier,
            session_id=f"s{identifier}",
            transcript="volume 30",
            route="rule",
            status="ok",
            created_at=when,
        )
    )


# The windows in the spec


def test_a_conversation_inside_ninety_days_survives(store: Store) -> None:
    a_conversation(store, age_days=89, identifier="fresh")

    clean_up(store.connection, windows=Windows(), now=NOW)

    assert store.commands.get("fresh") is not None
    assert store.messages.get("mfresh") is not None
    assert store.sessions.get("sfresh") is not None


def test_a_conversation_past_ninety_days_goes(store: Store) -> None:
    a_conversation(store, age_days=91, identifier="stale")

    removed = clean_up(store.connection, windows=Windows(), now=NOW)

    assert store.commands.get("stale") is None
    assert store.messages.get("mstale") is None
    assert store.sessions.get("sstale") is None
    assert removed.commands == 1
    assert removed.messages == 1
    assert removed.sessions == 1


def test_only_the_rows_past_the_window_go(store: Store) -> None:
    a_conversation(store, age_days=91, identifier="old")
    a_conversation(store, age_days=10, identifier="new")

    clean_up(store.connection, windows=Windows(), now=NOW)

    assert store.commands.count() == 1
    assert store.commands.get("new") is not None


def test_an_audit_row_inside_a_hundred_and_eighty_days_survives(store: Store) -> None:
    command = a_conversation(store, age_days=179, identifier="audited")
    record_action(
        store.connection,
        command_id=command.id,
        plugin_id="system",
        tool="set_volume",
        arguments={"percent": 30},
        params=PARAMS,
        risk_tier=1,
        confirmation="voice",
        status="ok",
    )
    store.connection.execute(
        "UPDATE actions SET created_at = ?", ((NOW - timedelta(days=179)).isoformat(),)
    )

    removed = clean_up(store.connection, windows=Windows(), now=NOW)

    assert removed.actions == 0
    assert store.actions.for_command(command.id)


def test_an_audit_row_past_a_hundred_and_eighty_days_goes(store: Store) -> None:
    command = a_conversation(store, age_days=181, identifier="ancient")
    record_action(
        store.connection,
        command_id=command.id,
        plugin_id="system",
        tool="set_volume",
        arguments={"percent": 30},
        params=PARAMS,
        risk_tier=1,
        confirmation="voice",
        status="ok",
    )
    store.connection.execute(
        "UPDATE actions SET created_at = ?", ((NOW - timedelta(days=181)).isoformat(),)
    )

    removed = clean_up(store.connection, windows=Windows(), now=NOW)

    assert removed.actions == 1
    assert store.actions.for_command(command.id) == []


def test_a_command_with_actions_waits_for_them(store: Store) -> None:
    """The foreign key, not the policy: an action points at its command.

    A command 100 days old is past the conversation window, but its actions are
    kept for 180. Deleting the command would break `actions.command_id`, so it
    stays until the audit rows age out — the gap `06-data-model.md` leaves open.
    """
    command = a_conversation(store, age_days=100, identifier="busy")
    record_action(
        store.connection,
        command_id=command.id,
        plugin_id="system",
        tool="set_volume",
        arguments={"percent": 30},
        params=PARAMS,
        risk_tier=1,
        confirmation="voice",
        status="ok",
    )
    store.connection.execute(
        "UPDATE actions SET created_at = ?", ((NOW - timedelta(days=100)).isoformat(),)
    )

    removed = clean_up(store.connection, windows=Windows(), now=NOW)

    assert removed.commands == 0
    assert store.commands.get("busy") is not None

    # Once the audit rows are past their own window, both go.
    later = NOW + timedelta(days=81)
    clean_up(store.connection, windows=Windows(), now=later)

    assert store.actions.for_command(command.id) == []
    assert store.commands.get("busy") is None


def test_memories_and_tasks_are_kept_until_the_user_deletes_them(store: Store) -> None:
    old = NOW - timedelta(days=400)
    store.memories.add(Memory(id="m1", kind="fact", content="semester ends in may", created_at=old))
    store.tasks.add(Task(id="t1", title="call the bank", created_at=old))

    removed = clean_up(store.connection, windows=Windows(), now=NOW)

    assert removed.memories == 0
    assert store.memories.get("m1") is not None
    assert store.tasks.get("t1") is not None


def test_a_memory_the_user_gave_an_expiry_goes_when_it_expires(store: Store) -> None:
    store.memories.add(
        Memory(
            id="m2",
            kind="note",
            content="lab at four today",
            created_at=NOW - timedelta(days=2),
            expires_at=NOW - timedelta(hours=1),
        )
    )
    store.memories.add(
        Memory(
            id="m3",
            kind="note",
            content="lab at four tomorrow",
            created_at=NOW,
            expires_at=NOW + timedelta(days=1),
        )
    )

    removed = clean_up(store.connection, windows=Windows(), now=NOW)

    assert removed.memories == 1
    assert store.memories.get("m2") is None
    assert store.memories.get("m3") is not None


def test_metrics_are_kept_for_a_year(store: Store) -> None:
    store.metrics.put(MetricsDay(day="2026-12-01", commands=5, ok=5))
    store.metrics.put(MetricsDay(day="2025-01-01", commands=5, ok=5))

    removed = clean_up(store.connection, windows=Windows(), now=NOW)

    assert removed.metrics == 1
    assert store.metrics.get("2026-12-01") is not None
    assert store.metrics.get("2025-01-01") is None


def test_rotated_logs_older_than_fourteen_days_go(store: Store, tmp_path: Path) -> None:
    logs = tmp_path / "logs"
    logs.mkdir()
    live = logs / "scout.log"
    rotated = logs / "scout.log.2026-12-01"
    for path in (live, rotated):
        path.write_text("line\n", encoding="utf-8")
    old = (NOW - timedelta(days=20)).timestamp()
    os.utime(rotated, (old, old))
    os.utime(live, (old, old))

    removed = clean_up(store.connection, windows=Windows(), logs_dir=logs, now=NOW)

    assert removed.log_files == 1
    assert not rotated.exists()
    assert live.exists(), "the live file is open; its age is its first line's"


def test_a_window_of_none_keeps_everything(store: Store) -> None:
    a_conversation(store, age_days=1000, identifier="forever")

    removed = clean_up(
        store.connection,
        windows=Windows(conversations_days=None, actions_days=None, metrics_days=None),
        now=NOW,
    )

    assert removed.total == 0
    assert store.commands.get("forever") is not None


# Settings


def test_the_user_can_shorten_a_window(store: Store) -> None:
    store.settings.set_value("retention.conversations_days", 7)

    windows = windows_from_settings(store.connection)

    assert windows.conversations_days == 7
    assert windows.actions_days == 180, "an unset window keeps its default"


def test_a_window_that_is_not_a_number_falls_back_to_the_default(store: Store) -> None:
    store.settings.set_value("retention.conversations_days", "whenever")

    windows = windows_from_settings(store.connection)

    assert windows.conversations_days == 90


def test_clean_up_reads_the_settings_when_no_windows_are_given(store: Store) -> None:
    store.settings.set_value("retention.conversations_days", 7)
    a_conversation(store, age_days=8, identifier="shortened")

    clean_up(store.connection, now=NOW)

    assert store.commands.get("shortened") is None


# The cache


def test_the_screenshot_cache_is_emptied(tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "screen-1.png").write_bytes(b"not really a png")
    (cache / "screen-2.png").write_bytes(b"nor this")

    removed = empty_cache(cache)

    assert removed == 2
    assert list(cache.iterdir()) == []


def test_emptying_a_cache_that_is_not_there_is_not_an_error(tmp_path: Path) -> None:
    assert empty_cache(tmp_path / "nothing") == 0


# The daily job


async def test_the_job_runs_once_when_asked(store: Store) -> None:
    a_conversation(store, age_days=91, identifier="jobbed")
    job = RetentionJob(store.connection)

    result = await job.run_once()

    assert result.commands == 1
    assert job.last is result


async def _first_run(job: RetentionJob) -> None:
    """Wait for the job's first clean-up, and fail rather than hang."""
    for _ in range(500):
        if job.last is not None:
            return
        await asyncio.sleep(0.01)
    pytest.fail("the job never finished a clean-up")


async def test_a_started_job_removes_what_has_expired(store: Store, tmp_path: Path) -> None:
    """Through `start()`, which is how the core runs it.

    `run_once` called from a test is on the thread that opened the connection
    whatever the loop does with it, so it cannot see a job that is not.
    """
    logs = tmp_path / "logs"
    logs.mkdir()
    rotated = logs / "scout.log.2020-01-01"
    rotated.write_text("line\n", encoding="utf-8")
    os.utime(rotated, (0, 0))
    a_conversation(store, age_days=1000, identifier="expired")
    job = RetentionJob(store.connection, logs_dir=logs)

    await job.start()
    try:
        await _first_run(job)
    finally:
        await job.stop()

    assert store.commands.get("expired") is None
    assert job.last is not None
    assert job.last.commands == 1
    assert job.last.log_files == 1
    assert not rotated.exists()


async def test_a_stopped_job_can_be_started_again(store: Store) -> None:
    job = RetentionJob(store.connection)
    await job.start()
    await _first_run(job)

    await job.stop()
    await job.stop()

    a_conversation(store, age_days=1000, identifier="later")
    job.last = None
    await job.start()
    await _first_run(job)
    await job.stop()
    assert store.commands.get("later") is None


# --- Copies of the database (T2.72) ------------------------------------------


def _backup_of(folder: Path, *, days_ago: int) -> Path:
    stamp = (NOW - timedelta(days=days_ago)).strftime("%Y%m%dT%H%M%SZ")
    path = folder / f"scout.{stamp}.bak"
    path.write_text("a copy", encoding="utf-8")
    return path


def test_a_copy_from_before_an_upgrade_ages_out(store: Store, tmp_path: Path) -> None:
    """It holds what the clean-up removes from the live file, so it cannot be
    kept for longer than the live file keeps it."""
    fresh = _backup_of(tmp_path, days_ago=13)
    old = _backup_of(tmp_path, days_ago=15)

    removed = clean_up(store.connection, data_dir=tmp_path, now=NOW)

    assert fresh.exists()
    assert not old.exists()
    assert removed.backups == 1


def test_a_copy_is_not_kept_longer_than_the_conversations_in_it(
    store: Store, tmp_path: Path
) -> None:
    old = _backup_of(tmp_path, days_ago=8)

    clean_up(store.connection, windows=Windows(conversations_days=7), data_dir=tmp_path, now=NOW)

    assert not old.exists()


async def test_the_running_job_removes_them_too(store: Store, tmp_path: Path) -> None:
    old = _backup_of(tmp_path, days_ago=4000)

    await RetentionJob(store.connection, data_dir=tmp_path).run_once()

    assert not old.exists()
