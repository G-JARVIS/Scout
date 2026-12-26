"""The golden set, run through the real rule router (T2.35).

`07-quality.md` keeps `tests/eval/commands.yaml` as the measure of whether
Scout understands what people say. Until now the file was only validated as a
file: ids unique, tiers consistent, every feature covered. Nothing routed it,
so a row saying `expected_route: llm` asserted nothing about the router, and
the row this file was written for -- "open the site where I practise coding
problems" -- went to `apps.open_app` with the whole sentence as the application
name for as long as that was true.

What is checked here is the half that needs no model and no audio, so it can
run on every commit:

**A command the set expects the brain to answer must not reach the rule route.**
That direction is the one with teeth. A phrase that over-matches does not fail
loudly; it answers confidently with the wrong tool, which is worse, and it is
exactly what a confidence floor and a word-greedy slot cannot catch on their
own.

The other direction -- a `rule` row reaching its tool -- is asserted too. The
list of rows no phrase reached used to live here, fourteen of them, each an
expected failure with a name: "turn the volume down", "next song", "shut down
the laptop", "pune ka weather batao". T2.42 wrote those phrases and the list is
empty, so the parametrisation is plain again. A row that stops routing now
fails, which is the point of having written them down.

The router here is built the way the core builds it: every shipped plugin's
phrases, **and** the trigger phrases of the modes the database ships with. The
modes were the reason three of those fourteen rows could not pass however many
phrases a plugin declared -- "study mode" is not a plugin phrase at all.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from scout.modes import rules_for
from scout.plugins import read_manifest
from scout.router import RuleRouter
from scout.store import apply_migrations, open_database
from scout.store.repositories import Store

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
COMMANDS = REPOSITORY_ROOT / "tests" / "eval" / "commands.yaml"
PLUGINS = REPOSITORY_ROOT / "plugins"
KEY = "e" * 64


def _rows() -> list[dict[str, Any]]:
    raw = yaml.safe_load(COMMANDS.read_text(encoding="utf-8"))
    return list(raw["commands"])


def _manifests() -> list[Any]:
    return [
        read_manifest(folder)
        for folder in sorted(PLUGINS.iterdir())
        if (folder / "plugin.toml").is_file()
    ]


MANIFESTS = _manifests()
SPOKEN_FOR = frozenset(
    [tool.name for manifest in MANIFESTS for tool in manifest.tools if tool.phrases]
    # The modes' own tools are not declared by a plugin manifest: their phrases
    # come from the database, and the pipeline answers them itself (T2.3).
    + ["start_mode", "stop_mode"]
)
"""Tools some plugin has written a phrase for.

A `rule` row for a tool nobody has given a phrase -- or has not built at all --
is a gap in the plugins, not a fault in the router, so those rows are skipped
by name rather than failed. They turn into coverage as the plugins land.
"""


def _shipped_modes(directory: Path) -> list[Any]:
    """The modes a fresh install has, read from the migrations themselves.

    Not a copy of them: a mode added or renamed in a migration shows up here
    without anybody remembering to update a fixture, which is what makes this
    an answer about what ships (T2.42).
    """
    path = directory / "modes.db"
    connection = open_database(path, KEY)
    try:
        apply_migrations(connection, path)
        return list(Store(connection).modes.all())
    finally:
        connection.close()


def _router(modes: list[Any]) -> RuleRouter:
    """Every phrase the core loads: the plugins', and the modes' triggers."""
    rules = []
    for manifest in MANIFESTS:
        rules.extend(manifest.rules)
    rules.extend(rules_for(modes))
    return RuleRouter(rules)


ROWS = _rows()
BRAIN = [row for row in ROWS if row["expected_route"] == "llm"]
RULE = [row for row in ROWS if row["expected_route"] == "rule"]


@pytest.fixture(scope="module")
def router(tmp_path_factory: pytest.TempPathFactory) -> RuleRouter:
    return _router(_shipped_modes(tmp_path_factory.mktemp("modes")))


@pytest.mark.parametrize("row", BRAIN, ids=[row["id"] for row in BRAIN])
def test_a_brain_routed_command_does_not_reach_the_rule_route(
    router: RuleRouter, row: dict[str, Any]
) -> None:
    """The direction that matters: no phrase may claim one of these."""
    decision = router.route(row["text"])

    assert decision.route == "llm", (
        f"{row['id']} was taken by {decision.intent} at {decision.confidence}: {row['text']!r}"
    )


@pytest.mark.parametrize("row", RULE, ids=[row["id"] for row in RULE])
def test_a_rule_routed_command_reaches_a_tool(router: RuleRouter, row: dict[str, Any]) -> None:
    """And the other direction, where a phrase exists for it."""
    wanted = set(row["expected_tool_calls"])
    if not wanted & SPOKEN_FOR:
        pytest.skip(
            f"no phrase for {', '.join(sorted(wanted)) or 'anything'} yet ({row['feature']})"
        )

    decision = router.route(row["text"])

    assert decision.route == "rule", (
        f"{row['id']} fell to the brain at {decision.confidence}: {row['text']!r}"
    )
    assert decision.tool in row["expected_tool_calls"], row["id"]
