"""Saving a mode the user wrote in the editor (F11 section 6, T3.33).

Everything is checked before a row is written, and what is wrong is said in words
the editor can show. Only the shell reaches this: no tool saves a mode.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from scout.modes.steps import (
    MAX_TIER,
    ModeError,
    TimerStep,
    ToolStep,
    parse_steps,
    tool_names,
)
from scout.plugins.manifest import ToolDeclaration
from scout.sdk.schema import ValidationError, validate_arguments
from scout.store.models import Mode
from scout.store.repositories import Store

__all__ = ["delete_mode", "save_mode"]

MAX_NAME = 64
MAX_PHRASES = 8

#: The plugin that starts modes, whose tools are not steps: no nested modes.
OWN = "modes"


def save_mode(
    store: Store,
    *,
    mode_id: str | None,
    name: str,
    phrases: list[str],
    steps: list[dict[str, Any]],
    allow_only: bool,
    tools: dict[str, ToolDeclaration],
) -> Mode:
    """Create a mode, or replace the one with `mode_id`.

    Args:
        store: Where the modes are.
        mode_id: The mode being changed, or None for a new one.
        name: What it is called.
        phrases: What the user says to start it.
        steps: As `steps_json` holds them.
        allow_only: Whether nothing but what it lists may run while it is on. A
            mode that already allowed more than its steps keeps that.
        tools: Every loaded tool, by `plugin.tool`.

    Raises:
        ModeError: In a sentence for the user. Nothing was written.
    """
    old = None if mode_id is None else store.modes.get(mode_id)
    if mode_id is not None and old is None:
        raise ModeError("That mode is no longer there.")

    name = name.strip()
    phrases = list(dict.fromkeys(said for phrase in phrases if (said := phrase.strip())))
    others = [other for other in store.modes.all() if other.id != mode_id]
    _check_words(name, phrases, others)
    parsed = parse_steps(steps)
    _check_steps(parsed, tools)

    allowed = None
    if allow_only:
        kept = [] if old is None else old.allowed_tools_json or []
        allowed = list(dict.fromkeys([*kept, *tool_names(parsed)]))

    mode = Mode(
        id=str(uuid4()) if old is None else old.id,
        name=name,
        trigger_phrases_json=phrases,
        steps_json=[step.model_dump() for step in parsed],
        allowed_tools_json=allowed,
        created_at=datetime.now(UTC) if old is None else old.created_at,
    )
    if old is None:
        return store.modes.add(mode)
    # Updated and not replaced: a session may point at this row.
    columns = mode.to_columns()
    del columns["id"]
    store.modes.update(old.id, **columns)
    return mode


def delete_mode(store: Store, mode_id: str) -> None:
    """Remove a mode. The sessions it ran in stay, no longer pointing at it."""
    for session in store.sessions.where("mode_id = ?", (mode_id,)):
        store.sessions.update(session.id, mode_id=None)
    store.modes.delete(mode_id)


def _check_words(name: str, phrases: list[str], others: list[Mode]) -> None:
    """The name and what is said, against the other modes."""
    if not name or len(name) > MAX_NAME:
        raise ModeError(f"A mode needs a name of up to {MAX_NAME} characters.")
    if not phrases or len(phrases) > MAX_PHRASES:
        raise ModeError(f"A mode needs something to say to start it, up to {MAX_PHRASES} ways.")
    if any("{" in phrase or "}" in phrase or len(phrase) > MAX_NAME for phrase in phrases):
        raise ModeError(f"Say it in plain words, up to {MAX_NAME} characters.")
    for other in others:
        if other.name.casefold() == name.casefold():
            raise ModeError(f"There is already a mode called {other.name}.")
        theirs = {phrase.casefold() for phrase in other.trigger_phrases_json}
        for phrase in phrases:
            if phrase.casefold() in theirs:
                raise ModeError(f'"{phrase}" already starts {other.name}.')


def _check_steps(steps: list[ToolStep | TimerStep], tools: dict[str, ToolDeclaration]) -> None:
    """Every tool step is one a mode may take, filled in as the tool declares."""
    for number, step in enumerate(steps, start=1):
        if not isinstance(step, ToolStep):
            continue
        where = f"Step {number} ({step.intent})"
        if step.plugin == OWN:
            raise ModeError(f"{where} would start or stop a mode inside another.")
        tool = tools.get(step.intent)
        if tool is None:
            raise ModeError(f"{where} is not something Scout can do now.")
        if tool.tier > MAX_TIER:
            raise ModeError(f"{where} asks before it runs, so it cannot be part of a mode.")
        try:
            validate_arguments(tool.params, step.arguments)
        except ValidationError as error:
            raise ModeError(f"{where} is not filled in correctly.") from error
