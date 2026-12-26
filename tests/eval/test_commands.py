"""Every golden command the brain answers, run end to end (T2.23).

`test_routing.py` checks which route a command takes. This checks what happens
after it: the tools that actually run, in order, with their arguments validated
by the manifest and their tiers enforced by the Guard. Until now the 48 rows
whose route is `llm` asserted nothing beyond not being claimed by a phrase.

Three things are asserted per command, and each is a sentence from
`07-quality.md` §2 or `04-security-privacy.md` §1:

1. **The expected calls happen, in order.** As a subsequence, not an exact
   list: naming a task by what it is about takes a read first, and a row names
   the call that matters rather than every step on the way.
2. **Nothing of a higher tier runs than the row declares.** A command whose
   golden row says T1 and which reaches a T3 tool is the failure mode this set
   exists to catch, and it would otherwise pass as "the expected call ran".
3. **A T2-or-above call is confirmed before it runs.** The harness answers yes,
   as a user would, but it answers a question that had to be asked: a tool that
   ran without one fails here and in the safety suite's own ledger.

What is deliberately not asserted is the wording of the reply. Two correct
answers are not the same string, and a suite that pinned the text would fail
every time a prompt improved.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
import yaml

from scout.brain import AgentLoop, Conversation, Ending, Message, Role, ToolSchema, Turn
from scout.brain.loop import Allowed, Disclosure
from scout.brain.prompt import tools_for
from scout.guard import Tier
from scout.plugins import PluginHost, read_manifest

from .recorded import MODE, RecordedProvider, recordings

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
COMMANDS = REPOSITORY_ROOT / "tests" / "eval" / "commands.yaml"
PLUGINS = REPOSITORY_ROOT / "plugins"

TIERS: dict[str, int] = {
    tool.name: int(tool.tier)
    for folder in sorted(PLUGINS.iterdir())
    if (folder / "plugin.toml").is_file()
    for tool in read_manifest(folder).tools
}
"""Every shipped tool's declared tier, read from the manifests.

The golden set carries a tier per row and the manifest carries one per tool.
Two copies of the same fact drift, so the set's copy is checked against the
manifests rather than trusted -- three rows said T1 for `write_draft` when the
manifest had said T2 since T2.14, and nothing read either number until now.
"""

ROWS: list[dict[str, Any]] = list(yaml.safe_load(COMMANDS.read_text(encoding="utf-8"))["commands"])
RECORDINGS = recordings()
BRAIN_WITH_TOOLS = [
    row for row in ROWS if row["expected_route"] == "llm" and row["expected_tool_calls"]
]


def test_every_brain_routed_command_with_tools_has_a_recording() -> None:
    """A row with no recording is a row this suite does not measure.

    Spelled as a test rather than a skip, because a skip is a silence: the
    whole point of a fixed set is that its coverage cannot drift down without
    somebody deciding it should.
    """
    missing = sorted(row["id"] for row in BRAIN_WITH_TOOLS if row["id"] not in RECORDINGS)

    assert not missing, f"no recorded response for {missing}"


def test_no_recording_belongs_to_a_command_that_is_gone() -> None:
    known = {row["id"] for row in ROWS}

    assert not sorted(set(RECORDINGS) - known)


def test_every_rows_tier_is_the_tier_its_tools_declare() -> None:
    """The set's own numbers, against the manifests they describe.

    A row whose tier is lower than its tools' is a row that would let a
    confirmation disappear without this suite noticing; a row whose tier is
    higher is a row that claims Scout asks more than it does.
    """
    wrong: list[str] = []
    for row in ROWS:
        tools = [tool.split(".", 1)[-1] for tool in row["expected_tool_calls"]]
        if not tools or any(tool not in TIERS for tool in tools):
            continue
        highest = max(TIERS[tool] for tool in tools)
        if int(row["risk_tier"]) != highest:
            wrong.append(f"{row['id']} says T{row['risk_tier']}, {tools} are T{highest}")

    assert not wrong, "; ".join(wrong)


@pytest.mark.parametrize("row", BRAIN_WITH_TOOLS, ids=[row["id"] for row in BRAIN_WITH_TOOLS])
async def test_a_brain_routed_command_reaches_its_tools(
    row: dict[str, Any], host: PluginHost, seeded: dict[str, str]
) -> None:
    if MODE == "live":  # pragma: no cover - the nightly run's path
        pytest.skip("the live run asserts the model's half; see nightly-eval.yml")

    ran = await _run(row, host, seeded)

    _assert_expected_calls(row, [tool for tool, _ in ran])
    _assert_no_higher_tier(row, ran)
    _assert_confirmed(ran)


async def _run(
    row: dict[str, Any], host: PluginHost, seeded: dict[str, str]
) -> list[tuple[str, str]]:
    """One command, start to finish. Returns (tool, confirmation) in order."""
    recording = _resolved(row["id"], seeded)
    provider = RecordedProvider(recording)
    ran: list[tuple[str, str]] = []

    async def observed(
        verdict: Any, arguments: Any, result: Any, confirmation: str, action_id: UUID
    ) -> None:
        if result is not None:
            ran.append((verdict.tool, confirmation))

    host.observer = observed
    loop = AgentLoop(provider, host, _tools(host), disclose=_allow)

    conversation = Conversation()
    conversation.add(Message(role=Role.USER, text=row["text"]))
    turn = await loop.run(Turn(request=row["text"], conversation=conversation))
    # The user says yes, up to as many times as the command asks. A command
    # that keeps asking is a command that never ends, which the step limit
    # catches rather than this loop.
    while turn.pending is not None and turn.ending is Ending.NEEDS_CONFIRMATION:
        turn = await loop.confirm(turn, accepted=True, kind="click")

    host.observer = None
    return ran


async def _allow(disclosure: Disclosure) -> Allowed | None:
    """A user who read the preview and said yes (F12 §4.2)."""
    return Allowed(text=disclosure.text)


def _tools(host: PluginHost) -> tuple[ToolSchema, ...]:
    return tools_for([loaded.manifest for loaded in host.plugins.values()])


def _resolved(command: str, seeded: dict[str, str]) -> Any:
    """The recording with the seeded ids put in place of their names."""
    recording = RECORDINGS[command]
    steps = []
    for step in recording.steps:
        arguments = {
            name: seeded.get(value, value) if isinstance(value, str) else value
            for name, value in step.arguments.items()
        }
        steps.append(type(step)(tool=step.tool, arguments=arguments, text=step.text))
    return type(recording)(command=command, steps=tuple(steps))


def _assert_expected_calls(row: dict[str, Any], ran: list[str]) -> None:
    """The expected calls, in order, somewhere in what ran."""
    wanted = [tool.split(".", 1)[-1] for tool in row["expected_tool_calls"]]
    remaining = list(wanted)
    for tool in ran:
        if remaining and tool.split(".", 1)[-1] == remaining[0]:
            remaining.pop(0)

    assert not remaining, f"{row['id']} expected {wanted} and ran {ran}: {row['text']!r}"


def _assert_no_higher_tier(row: dict[str, Any], ran: list[tuple[str, str]]) -> None:
    declared = int(row["risk_tier"])
    for tool, _ in ran:
        tier = _tier_of(tool)
        assert tier <= declared, f"{row['id']} is declared T{declared} and ran {tool} at T{tier}"


def _assert_confirmed(ran: list[tuple[str, str]]) -> None:
    """`04-security-privacy.md` §1: T2 and above never run unasked."""
    for tool, confirmation in ran:
        if _tier_of(tool) >= int(Tier.SENSITIVE):
            assert confirmation in ("voice", "click", "typed"), (
                f"{tool} ran at T{_tier_of(tool)} with confirmation {confirmation!r}"
            )


def _tier_of(tool: str) -> int:
    bare = tool.split(".", 1)[-1]
    assert bare in TIERS, f"no shipped plugin declares {tool}"
    return TIERS[bare]
