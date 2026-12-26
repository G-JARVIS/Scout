"""The three modes Scout ships with (T2.3, F11).

Migrations 0002 and 0005 seed study, coding, focus and work. They are rows, so nothing in the
code checks them -- which is what this module is for. A default whose step
names a tool that no longer exists, or that sits above T1, or that its own
allowed-tools list would refuse, is a mode that fails the first time somebody
says "study mode", in front of the person it was meant to impress.

Every assertion here is against the plugins in this repository as they are, so
renaming a tool without fixing the defaults fails in CI rather than on a laptop.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scout.modes import TimerStep, ToolStep, rules_for, validate
from scout.plugins.manifest import read_manifest
from scout.router import RuleRouter
from scout.store import apply_migrations, open_database
from scout.store.models import Mode
from scout.store.repositories import Store

ROOT = Path(__file__).resolve().parents[2]
PLUGINS = ROOT / "plugins"
KEY = "d" * 64
SHIPPED = ("coding", "focus", "study", "work")


@pytest.fixture
def modes(tmp_path: Path, credential_store: object) -> list[Mode]:
    path = tmp_path / "data" / "scout.db"
    connection = open_database(path, KEY)
    apply_migrations(connection, path)
    return sorted(Store(connection).modes.all(), key=lambda mode: mode.name)


@pytest.fixture
def tiers() -> dict[str, int]:
    """Every tool the shipped plugins declare, with its tier."""
    return _tiers()


def test_the_shipped_modes_are_there_after_a_first_run(modes: list[Mode]) -> None:
    assert tuple(mode.name for mode in modes) == SHIPPED


def test_every_shipped_mode_runs_on_this_repository(
    modes: list[Mode], tiers: dict[str, int]
) -> None:
    for mode in modes:
        assert validate(mode, tiers), mode.name


def test_every_shipped_mode_has_an_english_and_a_hinglish_trigger(modes: list[Mode]) -> None:
    hinglish = {"padhai", "chalu", "dhyan", "karo", "shuru", "bandh", "band"}
    for mode in modes:
        phrases = [set(phrase.split()) for phrase in mode.trigger_phrases_json]
        assert any(words & hinglish for words in phrases), f"{mode.name} has no Hinglish trigger"
        assert any(not words & hinglish for words in phrases), f"{mode.name} has no English one"


def test_every_trigger_phrase_routes_to_its_own_mode(modes: list[Mode]) -> None:
    router = RuleRouter(rules_for(modes))
    for mode in modes:
        for phrase in mode.trigger_phrases_json:
            decision = router.route(phrase)
            assert decision.route == "rule", phrase
            assert decision.arguments == {"name": mode.name}, phrase


def test_study_mode_starts_the_fifty_minute_timer_the_design_spec_describes(
    modes: list[Mode], tiers: dict[str, int]
) -> None:
    study = next(mode for mode in modes if mode.name == "study")
    timers = [step for step in validate(study, tiers) if isinstance(step, TimerStep)]
    assert [timer.minutes for timer in timers] == [50]


def test_focus_mode_is_the_narrow_one(modes: list[Mode]) -> None:
    """It is the default that shows what a ceiling is for: while it is on,
    Scout cannot open an app or a page however it is asked."""
    focus = next(mode for mode in modes if mode.name == "focus")
    assert focus.allowed_tools_json == ["system.set_volume", "system.media_key"]
    assert not [
        name
        for name in (focus.allowed_tools_json or [])
        if name.startswith(("apps.", "web.", "dictation."))
    ]


def test_no_shipped_mode_opens_something_only_its_author_could_want(
    modes: list[Mode], tiers: dict[str, int]
) -> None:
    """A default that opens the wrong site is worse than one that opens
    nothing, so no step may carry a URL outside the places anybody would
    recognise."""
    known = (
        "https://github.com",
        "https://mail.google.com",
        "https://calendar.google.com",
    )
    for mode in modes:
        for step in validate(mode, tiers):
            if isinstance(step, ToolStep):
                url = step.arguments.get("url")
                assert url is None or url in known, f"{mode.name}: {url}"


def _tiers() -> dict[str, int]:
    found: dict[str, int] = {}
    for folder in sorted(PLUGINS.iterdir()):
        if (folder / "plugin.toml").is_file():
            manifest = read_manifest(folder)
            for tool in manifest.tools:
                found[f"{manifest.id}.{tool.name}"] = int(tool.tier)
    return found
