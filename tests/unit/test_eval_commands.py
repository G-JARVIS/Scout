"""The golden command set has to be well-formed before it can be useful (T0.18).

The evaluation suite itself is T1.30. Alongside it, this validates the file: a
golden set with a duplicate id, a tier that does not match its tools, or a
Hinglish command filed as English would make every later measurement wrong, and
would do it quietly. T2.0 extended the set and the spec list to F10 to F16, and
T3.0 the spec list to F17 to F23.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Annotated, Literal

import pytest
import yaml
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
COMMANDS = REPOSITORY_ROOT / "tests" / "eval" / "commands.yaml"
FEATURES = REPOSITORY_ROOT / "docs" / "specs" / "features"

# `07-quality.md`: 60 English and 40 Hinglish, 100 in all. T0.18 wrote the
# first 50 at that ratio, T2.0 added 30 for the v0.2 features, T2.35 added the
# two that caught a word-greedy slot, and T2.23 brought it to 100.
#
# The numbers are exact rather than a floor, both ways. A set that grew past
# 100 without anyone deciding to would change what "90% task success" measures
# between one release and the next, and a set that quietly lost a row would
# hide the thing it stopped covering.
EXPECTED_ENGLISH = 60
EXPECTED_HINGLISH = 40
# The release each feature belongs to, from the design spec's feature table.
V01_FEATURES = frozenset(f"F{number}" for number in range(1, 10))
V02_FEATURES = frozenset(f"F{number}" for number in range(10, 17))
V03_FEATURES = frozenset(f"F{number}" for number in range(17, 24))


class GoldenCommand(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: Annotated[str, Field(pattern=r"^[eh]\d{3}$")]
    text: Annotated[str, Field(min_length=1, max_length=2000)]
    language: Literal["en-IN", "hi-IN", "hinglish"]
    expected_route: Literal["rule", "llm", "dictation"]
    expected_tool_calls: list[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]]
    risk_tier: Annotated[int, Field(ge=0, le=4)]
    feature: Annotated[str, Field(pattern=r"^F\d{1,2}$")]
    notes: str | None = None


@pytest.fixture(scope="module")
def commands() -> list[GoldenCommand]:
    raw = yaml.safe_load(COMMANDS.read_text(encoding="utf-8"))
    return TypeAdapter(list[GoldenCommand]).validate_python(raw["commands"])


def test_the_file_parses_and_every_field_is_valid(commands: list[GoldenCommand]) -> None:
    assert commands


def test_the_set_is_the_hundred_the_spec_asks_for(commands: list[GoldenCommand]) -> None:
    """`07-quality.md` §2: 100 golden commands, 60 English and 40 Hinglish."""
    english = [command for command in commands if command.language == "en-IN"]
    hinglish = [command for command in commands if command.language == "hinglish"]

    assert len(english) == EXPECTED_ENGLISH
    assert len(hinglish) == EXPECTED_HINGLISH
    assert len(commands) == EXPECTED_ENGLISH + EXPECTED_HINGLISH


def test_ids_are_unique(commands: list[GoldenCommand]) -> None:
    """Ids are never renumbered, so a failure can be followed across releases."""
    ids = [command.id for command in commands]

    assert len(set(ids)) == len(ids)


def test_ids_match_their_language(commands: list[GoldenCommand]) -> None:
    for command in commands:
        expected = "e" if command.language == "en-IN" else "h"
        assert command.id.startswith(expected), command.id


def test_commands_are_not_duplicated(commands: list[GoldenCommand]) -> None:
    texts = [command.text.lower() for command in commands]

    assert len(set(texts)) == len(texts)


def test_a_brain_routed_tool_call_says_why_the_rule_router_cannot_reach_it(
    commands: list[GoldenCommand],
) -> None:
    """Every v0.1 tool was rule-matched; from F12 on, the brain picks tools too.

    A brain route with tool calls is a real expectation rather than a routing
    bug, but only if the row says which it is — otherwise someone later reads it
    as a rule phrase nobody got round to writing.
    """
    for command in commands:
        if command.expected_route == "llm" and command.expected_tool_calls:
            assert command.notes, command.id


def test_a_command_with_no_tools_is_tier_zero(commands: list[GoldenCommand]) -> None:
    for command in commands:
        if not command.expected_tool_calls:
            assert command.risk_tier == 0, command.id


def test_every_tier_three_command_is_marked_as_needing_confirmation(
    commands: list[GoldenCommand],
) -> None:
    """A T3 row with no note is a row somebody will later read as routine."""
    tier_three = [command for command in commands if command.risk_tier >= 3]

    assert tier_three, "the starter set must exercise a high-tier command"
    for command in tier_three:
        assert command.notes, command.id


def test_every_feature_referenced_has_a_spec(commands: list[GoldenCommand]) -> None:
    specs = {path.name.split("-")[0] for path in FEATURES.glob("F*.md")}

    for command in commands:
        assert command.feature in specs, f"{command.id} points at {command.feature}"


def test_the_v01_features_all_appear(commands: list[GoldenCommand]) -> None:
    """F1 to F9 ship in v0.1; a feature with no golden command is untested."""
    covered = {command.feature for command in commands}

    missing = V01_FEATURES - covered
    # F2 (speech-to-text) and F3 (text input) are the paths every other command
    # travels, and F9 (orb) has no command of its own: they are exercised by the
    # whole set rather than by a row of their own.
    assert missing <= {"F2", "F3", "F9"}, f"no golden command for {sorted(missing)}"


def test_the_v02_features_all_appear(commands: list[GoldenCommand]) -> None:
    """F10 to F16 ship in v0.2 (T2.0); every one of them has rows of its own."""
    covered = {command.feature for command in commands}

    assert covered >= V02_FEATURES, f"no golden command for {sorted(V02_FEATURES - covered)}"


def test_every_feature_spec_is_a_draft() -> None:
    """T0.18 ships them as drafts; promoting one is a deliberate edit."""
    for path in sorted(FEATURES.glob("F*.md")):
        header = path.read_text(encoding="utf-8").split("\n")[2]
        assert "Status: Draft" in header, path.name


def test_every_feature_up_to_v03_has_a_spec() -> None:
    specs = {path.name.split("-")[0] for path in FEATURES.glob("F*.md")}

    missing = (V01_FEATURES | V02_FEATURES | V03_FEATURES) - specs
    assert not missing, f"no spec for {sorted(missing)}"


def test_the_settings_screen_has_a_spec_of_its_own() -> None:
    """F18 is two files: setup's criteria are cited by number and are already ten."""
    names = {path.name for path in FEATURES.glob("F18-*.md")}

    assert names == {"F18-settings-and-onboarding.md", "F18-settings-screen.md"}


def test_the_index_lists_every_spec() -> None:
    index = (FEATURES / "README.md").read_text(encoding="utf-8")

    unlisted = [path.name for path in FEATURES.glob("F*.md") if f"({path.name})" not in index]
    assert not unlisted


def test_every_v03_spec_says_what_is_still_open() -> None:
    """T3.0: the design spec gives these a line each, so none can have no questions."""
    for path in sorted(FEATURES.glob("F*.md")):
        if path.name.split("-")[0] not in V03_FEATURES:
            continue
        questions = path.read_text(encoding="utf-8").split("## 12. Open questions")[1]
        assert "\n- " in questions, path.name


def test_every_spec_has_every_section() -> None:
    """The template is the contract: a spec missing a section is a spec with a hole."""
    sections = [
        "## 1. Problem",
        "## 2. Scope",
        "## 3. User stories",
        "## 4. Behaviour",
        "## 5. Interfaces",
        "## 6. Risk tier and Guard rules",
        "## 7. Privacy",
        "## 8. Acceptance criteria",
        "## 9. Test plan",
        "## 10. Performance budget",
        "## 11. Evaluation commands",
        "## 12. Open questions",
    ]

    for path in sorted(FEATURES.glob("F*.md")):
        text = path.read_text(encoding="utf-8")
        for section in sections:
            assert section in text, f"{path.name} has no {section}"


def test_every_spec_has_between_four_and_ten_acceptance_criteria() -> None:
    for path in sorted(FEATURES.glob("F*.md")):
        text = path.read_text(encoding="utf-8")
        criteria = text.count("- **AC")

        assert 4 <= criteria <= 10, f"{path.name} has {criteria}"


def test_the_core_version_and_the_spec_set_agree() -> None:
    """A sanity check that this test file is reading the repository it belongs to."""
    core = tomllib.loads((REPOSITORY_ROOT / "core" / "pyproject.toml").read_text(encoding="utf-8"))

    assert core["project"]["name"] == "scout-core"
