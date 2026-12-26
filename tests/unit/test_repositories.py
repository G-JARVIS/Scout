"""Typed rows in and out, and the one table that refuses to change (T2.1).

Two things are being checked here. The first is that `models.py` and
`repositories.py` agree with the schema: a model whose fields do not match its
table is a model that only fails when somebody writes a row. The second is the
append-only rule — the audit log is the record of what Scout did to someone's
machine, so the interesting tests are the ones that try to edit it.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from scout.store import apply_migrations, open_database
from scout.store.models import (
    Action,
    Command,
    Memory,
    MemoryVector,
    Message,
    MetricsDay,
    Mode,
    Plugin,
    Provider,
    Session,
    Setting,
    Task,
)
from scout.store.repositories import AppendOnlyError, Store
from scout.store.transfer import EXPORT_TABLES

KEY = "b" * 64
NOW = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)


@pytest.fixture
def store(tmp_path: Path, credential_store: object) -> Store:
    path = tmp_path / "data" / "scout.db"
    connection = open_database(path, KEY)
    apply_migrations(connection, path)
    return Store(connection)


def a_session(store: Store, *, started_at: datetime = NOW) -> Session:
    return store.sessions.add(
        Session(id=f"s-{started_at.timestamp()}", channel="voice", started_at=started_at)
    )


def a_command(store: Store, *, created_at: datetime = NOW, identifier: str = "c1") -> Command:
    session = a_session(store, started_at=created_at)
    return store.commands.add(
        Command(
            id=identifier,
            session_id=session.id,
            transcript="volume 30",
            route="rule",
            status="ok",
            created_at=created_at,
        )
    )


# Round trips


def test_a_row_comes_back_as_the_model_that_went_in(store: Store) -> None:
    command = a_command(store)

    read = store.commands.get("c1")

    assert read == command
    assert read is not None
    assert read.created_at == NOW


def test_a_time_comes_back_as_an_aware_datetime(store: Store) -> None:
    a_command(store)

    read = store.commands.get("c1")

    assert read is not None
    assert read.created_at.tzinfo is not None


def test_a_naive_time_is_refused(store: Store) -> None:
    with pytest.raises(ValueError, match="time zone"):
        Session(id="s9", channel="voice", started_at=datetime(2026, 12, 24, 10, 0))  # noqa: DTZ001


def test_a_boolean_is_stored_as_zero_or_one(store: Store) -> None:
    session = a_session(store)
    store.messages.add(
        Message(
            id="m1",
            session_id=session.id,
            role="user",
            content="what is on today",
            is_untrusted=True,
            created_at=NOW,
        )
    )

    raw = store.connection.execute("SELECT is_untrusted FROM messages WHERE id = 'm1'").fetchone()

    assert raw[0] == 1
    read = store.messages.get("m1")
    assert read is not None
    assert read.is_untrusted is True


def test_a_json_column_comes_back_as_its_real_shape(store: Store) -> None:
    # Not one of the three names migration 0002 ships: `modes.name` is unique.
    store.modes.add(
        Mode(
            id="mode1",
            name="revision",
            trigger_phrases_json=["revision mode", "revision mode chalu karo"],
            steps_json=[{"tool": "open_app", "arguments": {"name": "notepad"}}],
            allowed_tools_json=["open_app"],
            created_at=NOW,
        )
    )

    read = store.modes.by_name("revision")

    assert read is not None
    assert read.trigger_phrases_json == ["revision mode", "revision mode chalu karo"]
    assert read.steps_json[0]["tool"] == "open_app"


def test_a_json_column_is_stored_as_text(store: Store) -> None:
    """SQLite would store a Python list as its repr, which nothing can read back."""
    store.modes.add(
        Mode(
            id="mode2",
            name="gardening",
            trigger_phrases_json=["gardening mode"],
            steps_json=[],
            created_at=NOW,
        )
    )

    raw = store.connection.execute(
        "SELECT trigger_phrases_json FROM modes WHERE id = 'mode2'"
    ).fetchone()

    assert raw[0] == '["gardening mode"]'


def test_a_setting_keeps_whatever_json_shape_it_was_given(store: Store) -> None:
    store.settings.set_value("retention.conversations_days", 30)
    store.settings.set_value("wake_word", {"phrase": "hey scout", "enabled": True})

    assert store.settings.value("retention.conversations_days") == 30
    assert store.settings.value("wake_word") == {"phrase": "hey scout", "enabled": True}
    assert store.settings.value("nothing_here", "fallback") == "fallback"


def test_an_embedding_survives_the_vector_table(store: Store) -> None:
    embedding = [0.5] * 384
    store.memory_vectors.add(MemoryVector(memory_id="mem1", embedding=embedding))

    read = store.memory_vectors.get("mem1")

    assert read is not None
    assert len(read.embedding) == 384
    assert read.embedding[0] == pytest.approx(0.5)


def test_every_table_in_the_export_list_has_a_repository(store: Store) -> None:
    """A table nobody can read through a repository is a table written by hand."""
    tables = {
        repository.model.TABLE
        for name in dir(Store)
        if not name.startswith("_") and name not in {"connection", "forget_memory"}
        if (repository := getattr(store, name)) is not None
    }

    assert tables == set(EXPORT_TABLES)


def test_an_unknown_column_is_refused_rather_than_interpolated(store: Store) -> None:
    a_command(store)

    with pytest.raises(Exception, match="no column"):
        store.commands.update("c1", transcript_drop_table="x")


# The audit log


def an_action(store: Store, *, created_at: datetime = NOW) -> Action:
    return Action(
        id="a1",
        command_id="c1",
        seq=1,
        plugin_id="system",
        tool="set_volume",
        args_json={"percent": 30},
        risk_tier=1,
        confirmation="voice",
        status="ok",
        created_at=created_at,
        prev_hash=None,
        row_hash="deadbeef",
    )


def test_the_audit_log_cannot_be_appended_to_except_through_records(store: Store) -> None:
    a_command(store)

    with pytest.raises(AppendOnlyError, match="record_action"):
        store.actions.add(an_action(store))


def test_an_audit_row_cannot_be_updated(store: Store) -> None:
    with pytest.raises(AppendOnlyError, match="append-only"):
        store.actions.update("a1", status="undone")


def test_an_audit_row_cannot_be_deleted(store: Store) -> None:
    with pytest.raises(AppendOnlyError, match="append-only"):
        store.actions.delete("a1")


def test_the_audit_log_cannot_be_cleared(store: Store) -> None:
    with pytest.raises(AppendOnlyError, match="append-only"):
        store.actions.delete_all()

    with pytest.raises(AppendOnlyError, match="append-only"):
        store.actions.delete_where("1 = 1")


def test_an_audit_row_cannot_be_replaced(store: Store) -> None:
    with pytest.raises(AppendOnlyError, match="cannot be replaced"):
        store.actions.put(an_action(store))


# The finders each feature needs


def test_pinned_memories_are_found(store: Store) -> None:
    store.memories.add(
        Memory(id="m1", kind="preference", content="editor is vs code", pinned=True, created_at=NOW)
    )
    store.memories.add(Memory(id="m2", kind="note", content="buy milk", created_at=NOW))

    pinned = store.memories.pinned()

    assert [memory.id for memory in pinned] == ["m1"]


def test_a_memory_and_its_vector_go_together(store: Store) -> None:
    store.memories.add(Memory(id="m3", kind="fact", content="semester ends in may", created_at=NOW))
    store.memory_vectors.add(MemoryVector(memory_id="m3", embedding=[0.1] * 384))

    store.forget_memory("m3")

    assert store.memories.get("m3") is None
    assert store.memory_vectors.get("m3") is None


def test_open_tasks_come_back_soonest_first(store: Store) -> None:
    store.tasks.add(
        Task(id="t1", title="call the bank", remind_at=NOW + timedelta(days=2), created_at=NOW)
    )
    store.tasks.add(
        Task(id="t2", title="submit the form", remind_at=NOW + timedelta(hours=2), created_at=NOW)
    )
    store.tasks.add(Task(id="t3", title="done already", status="done", created_at=NOW))

    assert [task.id for task in store.tasks.open_tasks()] == ["t2", "t1"]
    assert [task.id for task in store.tasks.due(NOW + timedelta(hours=3))] == ["t2"]


def test_the_default_provider_is_the_one_marked_default(store: Store) -> None:
    store.providers.add(Provider(id="p1", kind="ollama", model="llama3"))
    store.providers.add(Provider(id="p2", kind="gemini", model="flash", is_default=True))

    default = store.providers.default()

    assert default is not None
    assert default.id == "p2"


def test_an_enabled_plugin_is_listed_and_a_disabled_one_is_not(store: Store) -> None:
    store.plugins.add(
        Plugin(
            id="apps",
            name="Apps",
            version="1.0.0",
            source="builtin",
            manifest_json={"id": "apps"},
            granted_permissions_json=["apps.launch"],
            sha256="0" * 64,
            installed_at=NOW,
        )
    )
    store.plugins.add(
        Plugin(
            id="portal",
            name="Portal",
            version="0.1.0",
            source="local",
            manifest_json={"id": "portal"},
            granted_permissions_json=[],
            enabled=False,
            sha256="1" * 64,
            installed_at=NOW,
        )
    )

    assert [plugin.id for plugin in store.plugins.enabled()] == ["apps"]


def test_metrics_are_keyed_by_day(store: Store) -> None:
    store.metrics.put(MetricsDay(day="2026-12-24", commands=12, ok=11, avg_total_ms=900))

    read = store.metrics.get("2026-12-24")

    assert read is not None
    assert read.ok == 11


def test_a_setting_written_twice_keeps_the_second_value(store: Store) -> None:
    store.settings.set_value("language", "en-IN")
    store.settings.set_value("language", "hinglish")

    assert store.settings.value("language") == "hinglish"
    assert store.settings.count() == 1


def test_the_count_and_the_rows_agree(store: Store) -> None:
    a_command(store, identifier="c1")
    a_command(store, created_at=NOW + timedelta(minutes=1), identifier="c2")

    assert store.commands.count() == 2
    assert {command.id for command in store.commands.all()} == {"c1", "c2"}
    assert len(store.commands.all(limit=1)) == 1


def test_a_setting_model_rejects_an_unknown_column(store: Store) -> None:
    """`extra="forbid"`: a row with a column the model does not know is a schema drift."""
    with pytest.raises(ValueError, match="extra"):
        Setting.from_row({"key": "k", "value_json": "1", "updated_at": NOW, "surprise": 2})
