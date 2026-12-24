"""Export everything, and delete everything (T2.1).

`06-data-model.md` §3 promises both. The tests here are about the promises
rather than the mechanics: that the export holds every table, that it holds no
secret the database did not already hold, and that deleting everything leaves a
database that still opens.
"""

from __future__ import annotations

import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

from scout.store import apply_migrations, open_database, schema_version
from scout.store.models import (
    Command,
    Memory,
    MemoryVector,
    Message,
    MetricsDay,
    Mode,
    Provider,
    Session,
    Task,
)
from scout.store.records import record_action
from scout.store.repositories import Store
from scout.store.transfer import (
    DELETE_ORDER,
    ERASE_CONFIRMATION,
    EXPORT_TABLES,
    delete_all,
    export_all,
)

KEY = "d" * 64
NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
DICTATION_PARAMS = {"text": {"type": "string", "sensitive": True}}


@pytest.fixture
def store(tmp_path: Path, credential_store: object) -> Store:
    path = tmp_path / "data" / "scout.db"
    connection = open_database(path, KEY)
    apply_migrations(connection, path)
    return Store(connection)


@pytest.fixture
def filled(store: Store) -> Store:
    """One row in every table a feature writes to."""
    store.profile.update(1, display_name="Gandharva")
    store.settings.set_value("language", "hinglish")
    store.providers.add(Provider(id="p1", kind="gemini", model="flash", secret_ref="provider/p1"))
    store.modes.add(
        Mode(
            id="mode1",
            name="revision",
            trigger_phrases_json=["revision mode"],
            steps_json=[],
            created_at=NOW,
        )
    )
    store.sessions.add(Session(id="s1", channel="voice", started_at=NOW))
    store.messages.add(
        Message(id="m1", session_id="s1", role="user", content="type my name", created_at=NOW)
    )
    store.commands.add(
        Command(
            id="c1",
            session_id="s1",
            transcript="type my name",
            route="rule",
            status="ok",
            created_at=NOW,
        )
    )
    record_action(
        store.connection,
        command_id="c1",
        plugin_id="dictation",
        tool="type_text",
        arguments={"text": "my bank password is hunter2"},
        params=DICTATION_PARAMS,
        risk_tier=2,
        confirmation="click",
        status="ok",
    )
    store.memories.add(Memory(id="mem1", kind="preference", content="vs code", created_at=NOW))
    store.memory_vectors.add(MemoryVector(memory_id="mem1", embedding=[0.25] * 384))
    store.tasks.add(Task(id="t1", title="submit the form", created_at=NOW))
    store.metrics.put(MetricsDay(day="2026-12-24", commands=1, ok=1))
    return store


# Export


def test_the_zip_holds_a_file_for_every_table(filled: Store, tmp_path: Path) -> None:
    export = export_all(filled.connection, tmp_path / "out", now=NOW)

    with zipfile.ZipFile(export.path) as archive:
        names = set(archive.namelist())

    assert names == {"manifest.json", *(f"tables/{table}.json" for table in EXPORT_TABLES)}


def test_the_manifest_says_what_the_export_is(filled: Store, tmp_path: Path) -> None:
    export = export_all(filled.connection, tmp_path / "out", now=NOW)

    with zipfile.ZipFile(export.path) as archive:
        manifest = json.loads(archive.read("manifest.json"))

    assert manifest["schema_version"] == schema_version(filled.connection)
    assert manifest["exported_at"] == NOW.isoformat()
    assert manifest["tables"]["commands"] == 1
    assert set(manifest["tables"]) == set(EXPORT_TABLES)


def test_the_rows_are_in_the_export(filled: Store, tmp_path: Path) -> None:
    export = export_all(filled.connection, tmp_path / "out", now=NOW)

    with zipfile.ZipFile(export.path) as archive:
        commands = json.loads(archive.read("tables/commands.json"))
        memories = json.loads(archive.read("tables/memories.json"))

    assert commands[0]["transcript"] == "type my name"
    assert memories[0]["content"] == "vs code"


def test_a_masked_argument_stays_masked_in_the_export(filled: Store, tmp_path: Path) -> None:
    """The real value was never written down, so there is nothing to leak."""
    export = export_all(filled.connection, tmp_path / "out", now=NOW)

    with zipfile.ZipFile(export.path) as archive:
        body = archive.read("tables/actions.json").decode("utf-8")

    assert "hunter2" not in body
    assert "***" in body


def test_the_export_holds_no_key(filled: Store, tmp_path: Path) -> None:
    export = export_all(filled.connection, tmp_path / "out", now=NOW)

    with zipfile.ZipFile(export.path) as archive:
        providers = json.loads(archive.read("tables/providers.json"))

    assert providers[0]["secret_ref"] == "provider/p1", "the name of an entry, not its contents"
    assert KEY not in export.path.read_bytes().decode("latin-1")


def test_an_embedding_is_exported_as_numbers(filled: Store, tmp_path: Path) -> None:
    export = export_all(filled.connection, tmp_path / "out", now=NOW)

    with zipfile.ZipFile(export.path) as archive:
        vectors = json.loads(archive.read("tables/memory_vectors.json"))

    assert len(vectors[0]["embedding"]) == 384
    assert vectors[0]["embedding"][0] == pytest.approx(0.25)


def test_an_empty_database_still_exports(store: Store, tmp_path: Path) -> None:
    export = export_all(store.connection, tmp_path / "out", now=NOW)

    with zipfile.ZipFile(export.path) as archive:
        assert json.loads(archive.read("tables/tasks.json")) == []
    assert export.rows["profile"] == 1


def test_the_file_is_named_for_the_moment_it_was_taken(store: Store, tmp_path: Path) -> None:
    export = export_all(store.connection, tmp_path / "out", now=NOW)

    assert export.path.name == "scout-export-20261224T120000Z.zip"
    assert export.bytes == export.path.stat().st_size


def test_an_explicit_path_is_used_as_given(store: Store, tmp_path: Path) -> None:
    export = export_all(store.connection, tmp_path / "mine.zip", now=NOW)

    assert export.path == tmp_path / "mine.zip"


# Delete everything


def test_deleting_everything_needs_the_word(filled: Store) -> None:
    with pytest.raises(ValueError, match="DELETE"):
        delete_all(filled.connection, confirmation="yes")

    assert filled.commands.count() == 1, "nothing was deleted"


def test_deleting_everything_empties_every_table(filled: Store) -> None:
    removed = delete_all(filled.connection, confirmation=ERASE_CONFIRMATION)

    for table in DELETE_ORDER:
        count = filled.connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]  # noqa: S608
        assert count == 0, table
    assert removed["commands"] == 1


def test_the_audit_log_goes_too(filled: Store) -> None:
    """The one path that may clear it: the user deleting their own data."""
    delete_all(filled.connection, confirmation=ERASE_CONFIRMATION)

    assert filled.connection.execute("SELECT count(*) FROM actions").fetchone()[0] == 0


def test_the_profile_row_survives_so_the_database_still_opens(filled: Store) -> None:
    version = schema_version(filled.connection)

    delete_all(filled.connection, confirmation=ERASE_CONFIRMATION)

    assert schema_version(filled.connection) == version
    profile = filled.profile.current()
    assert profile is not None
    assert profile.display_name == "", "the name is data; the row is plumbing"


def test_a_database_still_works_after_being_emptied(filled: Store) -> None:
    delete_all(filled.connection, confirmation=ERASE_CONFIRMATION)

    filled.sessions.add(Session(id="s2", channel="text", started_at=NOW))

    assert filled.sessions.count() == 1
