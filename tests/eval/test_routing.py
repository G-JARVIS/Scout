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

The other direction -- a `rule` row reaching its tool -- is asserted too, with
the rows no phrase reaches today listed by name as expected failures. A phrase
nobody has written is a gap in the plugins rather than a bug in the router, and
naming each one keeps it a decision instead of a silence: the list only
shortens, and a row that starts routing fails until it leaves the list.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from scout.plugins import read_manifest
from scout.router import RuleRouter

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
COMMANDS = REPOSITORY_ROOT / "tests" / "eval" / "commands.yaml"
PLUGINS = REPOSITORY_ROOT / "plugins"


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
    tool.name for manifest in MANIFESTS for tool in manifest.tools if tool.phrases
)
"""Tools some plugin has written a phrase for.

A `rule` row for a tool nobody has given a phrase -- or has not built at all --
is a gap in the plugins, not a fault in the router, so those rows are skipped
by name rather than failed. They turn into coverage as the plugins land.
"""


def _router() -> RuleRouter:
    """Every phrase every shipped plugin declares, as the core loads them."""
    rules = []
    for manifest in MANIFESTS:
        rules.extend(manifest.rules)
    return RuleRouter(rules)


KNOWN_GAPS: frozenset[str] = frozenset(
    {
        # Wordings the golden set has and no plugin declares a phrase for.
        # T2.42 writes them; every one is a real thing to say.
        "e004",  # "turn the volume up"
        "e010",  # "turn the volume down"
        "e011",  # "mute the volume"
        "e014",  # "next song"
        "e016",  # "shut down the laptop", not "the computer"
        "e034",  # "study mode", with no verb in front of it
        "e035",  # "start work mode" -- apps and modes both claim it, so it ties
        "h004",  # "youtube pe lofi laga do"
        "h006",  # "pune ka weather batao"
        "h008",  # "awaaz kam karo"
        "h010",  # "gaana rok do"
        "h012",  # "screen lock kar do", a word away from the phrase
        "h013",  # "laptop band kar do", not "computer band karo"
        "h023",  # "work mode shuru karo"
    }
)

ROWS = _rows()
BRAIN = [row for row in ROWS if row["expected_route"] == "llm"]
RULE = [row for row in ROWS if row["expected_route"] == "rule"]


@pytest.fixture(scope="module")
def router() -> RuleRouter:
    return _router()


@pytest.mark.parametrize("row", BRAIN, ids=[row["id"] for row in BRAIN])
def test_a_brain_routed_command_does_not_reach_the_rule_route(
    router: RuleRouter, row: dict[str, Any]
) -> None:
    """The direction that matters: no phrase may claim one of these."""
    decision = router.route(row["text"])

    assert decision.route == "llm", (
        f"{row['id']} was taken by {decision.intent} at {decision.confidence}: {row['text']!r}"
    )


def _rule_rows() -> list[Any]:
    return [
        pytest.param(
            row,
            id=row["id"],
            marks=pytest.mark.xfail(
                strict=True, reason=f"T2.42: no phrase reaches {row['text']!r} yet"
            )
            if row["id"] in KNOWN_GAPS
            else (),
        )
        for row in RULE
    ]


@pytest.mark.parametrize("row", _rule_rows())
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
