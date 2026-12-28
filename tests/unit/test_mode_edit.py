"""Saving and deleting a mode from the editor (F11 section 6, T3.33)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from scout.modes import ModeError
from scout.modes.edit import delete_mode, save_mode
from scout.plugins.manifest import ToolDeclaration, read_manifest
from scout.store import apply_migrations, open_database
from scout.store.models import Session
from scout.store.repositories import Store

KEY = "0" * 64
PLUGINS = Path(__file__).resolve().parents[2] / "plugins"


@pytest.fixture
def store(tmp_path: Path, credential_store: object) -> Iterator[Store]:
    path = tmp_path / "scout.db"
    connection = open_database(path, KEY)
    apply_migrations(connection, path)
    yield Store(connection)
    connection.close()


@pytest.fixture
def tools() -> dict[str, ToolDeclaration]:
    found = {}
    for folder in PLUGINS.iterdir():
        if (folder / "plugin.toml").is_file():
            manifest = read_manifest(folder)
            found.update({f"{manifest.id}.{tool.name}": tool for tool in manifest.tools})
    return found


OPEN = {"kind": "tool", "plugin": "apps", "tool": "open_app", "arguments": {"name": "notepad"}}


def save(store: Store, tools: dict[str, ToolDeclaration], **changes: Any) -> None:
    given: dict[str, Any] = {
        "mode_id": None,
        "name": "writing",
        "phrases": ["writing mode"],
        "steps": [OPEN],
        "allow_only": False,
    }
    save_mode(store, tools=tools, **{**given, **changes})


def test_a_new_mode_is_stored(store: Store, tools: dict[str, ToolDeclaration]) -> None:
    save(store, tools, name="  writing  ", steps=[OPEN, {"kind": "timer", "minutes": 25}])

    mode = store.modes.by_name("writing")
    assert mode is not None
    assert mode.trigger_phrases_json == ["writing mode"]
    assert [step["kind"] for step in mode.steps_json] == ["tool", "timer"]
    assert mode.allowed_tools_json is None


def test_changing_one_keeps_its_row(store: Store, tools: dict[str, ToolDeclaration]) -> None:
    save(store, tools)
    first = store.modes.by_name("writing")
    assert first is not None

    save(store, tools, mode_id=first.id, name="drafting", allow_only=True)

    changed = store.modes.get(first.id)
    assert changed is not None
    assert changed.name == "drafting"
    assert changed.allowed_tools_json == ["apps.open_app"]
    assert store.modes.by_name("writing") is None


def test_a_step_that_asks_first_is_refused_and_named(
    store: Store, tools: dict[str, ToolDeclaration]
) -> None:
    name = next(n for n, t in tools.items() if t.tier >= 2)
    plugin, called = name.split(".")

    with pytest.raises(ModeError, match=f"Step 2 .{name}. asks before it runs"):
        save(store, tools, steps=[OPEN, {"kind": "tool", "plugin": plugin, "tool": called}])

    assert store.modes.by_name("writing") is None


@pytest.mark.parametrize(
    ("changes", "said"),
    [
        ({"name": "  "}, "needs a name"),
        ({"name": "Study"}, "already a mode called"),
        ({"phrases": []}, "something to say"),
        ({"phrases": ["open {name}"]}, "plain words"),
        ({"phrases": ["study mode"]}, "already starts"),
        ({"steps": []}, "no steps"),
        ({"steps": [{**OPEN, "tool": "vanish"}]}, "not something Scout can do"),
        ({"steps": [{**OPEN, "arguments": {"name": 5}}]}, "Step 1"),
        ({"steps": [{**OPEN, "arguments": {}}]}, "Step 1"),
        (
            {"steps": [{"kind": "tool", "plugin": "modes", "tool": "stop_mode"}]},
            "inside another",
        ),
    ],
)
def test_what_cannot_be_saved_is_said(
    store: Store, tools: dict[str, ToolDeclaration], changes: dict[str, Any], said: str
) -> None:
    before = len(store.modes.all())

    with pytest.raises(ModeError, match=said):
        save(store, tools, **changes)

    assert len(store.modes.all()) == before


def test_a_mode_a_session_ran_in_can_still_be_changed_and_deleted(
    store: Store, tools: dict[str, ToolDeclaration]
) -> None:
    save(store, tools)
    mode = store.modes.by_name("writing")
    assert mode is not None
    store.sessions.add(
        Session(id=str(uuid4()), mode_id=mode.id, channel="voice", started_at=datetime.now(UTC))
    )

    save(store, tools, mode_id=mode.id, name="drafting")
    delete_mode(store, mode.id)

    assert store.modes.get(mode.id) is None
