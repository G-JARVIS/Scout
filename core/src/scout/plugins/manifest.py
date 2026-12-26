"""Reading and checking a `plugin.toml` (T1.21 to T1.24).

`02-architecture.md` §4's lifecycle: discover the folder, **validate the
manifest**, show the requested permissions, user approves, load. This module is
step two, and it is strict on purpose: everything after it — the router's
phrases, the Guard's tiers, the schema check — trusts what the manifest says,
so a manifest that is wrong in a way nobody notices is a hole in all three.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from scout.guard.tiers import Tier
from scout.router.rules import Rule, RuleError, rules_from_manifest
from scout.sdk.context import SCOPES
from scout.sdk.schema import Parameter, SchemaError, ValidationError, validate_arguments
from scout.version import as_numbers, core_version

__all__ = ["MANIFEST_NAME", "Manifest", "ManifestError", "ToolDeclaration"]

MANIFEST_NAME = "plugin.toml"

_SLOT: Final = re.compile(r"\{([a-z_][a-z0-9_]*)\}")


class ManifestError(ValueError):
    """A manifest the core will not load."""


@dataclass(frozen=True, slots=True)
class Phrase:
    """One wording a tool answers to, with whatever the wording itself means.

    `02-architecture.md` gives `phrases` as a list of strings, and most of them
    stay strings: the slots are the arguments. Some wordings carry an argument
    that is not in the words -- "next song" is `media_key` with `key = "next"`
    -- and those are written as a table (T2.42):

        phrases = [
            "pause the music",
            { say = "next song", args = { key = "next" } },
        ]
    """

    say: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ToolDeclaration:
    """One `[[tools]]` entry."""

    name: str
    description: str
    tier: Tier
    undoable: bool
    phrases: tuple[Phrase, ...]
    params: dict[str, Any] = field(default_factory=dict)
    refuse_when_untrusted: bool = False
    """Refuse this tool outright in a turn that has read untrusted content.

    `F5-talk-to-type.md` §6 needs it for `type_text`: a turn holding somebody
    else's words "may not use `type_text` at all", because a confirmation panel
    showing text cannot show who wrote it. The flag only ever tightens -- a
    plugin that omits it gets the ordinary rule, so this is not a way to opt
    out of anything (T2.31).
    """
    instead: str | None = None
    """What to offer when that refusal fires, in the user's words.

    The Guard explains the rule; the plugin that got refused says where the
    user can go instead, so the Guard needs to know nothing about `drafts`.
    """
    outside_effect: bool = False
    """Whether the call sends something out of Scout or starts something there.

    Opening an address sends whatever is written in it, and starting a program
    hands the machine to it, so in a turn that has read untrusted content the
    user is asked first whatever the tier (ADR 0010). Like the flag above it
    only tightens.
    """
    ask: str | None = None
    """What the confirmation asks, without the question mark: "Open {url}".

    A slot is one of the tool's own parameters, filled from the masked
    arguments (F9 §4.4). The description will not do: it is written for the
    model, and a user deciding on one line needs a line written for them.
    """


@dataclass(frozen=True, slots=True)
class Manifest:
    """A validated `plugin.toml`."""

    id: str
    name: str
    version: str
    description: str
    permissions: tuple[str, ...]
    tools: tuple[ToolDeclaration, ...]
    folder: Path
    min_core_version: tuple[int, int, int] = (0, 0, 0)
    """The oldest core this plugin says it works on (T2.1).

    Checked at read time rather than carried for information: a plugin written
    against an API this core does not have fails somewhere in the middle of a
    command, and the manifest is the one place it can say so first.
    """

    @property
    def rules(self) -> list[Rule]:
        """The phrases, as rules for the router."""
        return rules_from_manifest(
            {
                "id": self.id,
                "tools": [
                    {
                        "name": tool.name,
                        "risk_tier": int(tool.tier),
                        "phrases": [
                            {"say": phrase.say, "args": phrase.arguments} for phrase in tool.phrases
                        ],
                        "params": tool.params,
                    }
                    for tool in self.tools
                ],
            }
        )

    def tool(self, name: str) -> ToolDeclaration | None:
        return next((tool for tool in self.tools if tool.name == name), None)


MINIMUM_TIERS: Final[dict[str, Tier]] = {
    "system.power": Tier.DESTRUCTIVE,
    "keyboard.type": Tier.SENSITIVE,
    "clipboard.read": Tier.SENSITIVE,
    "screen.capture": Tier.SENSITIVE,
    "browser.automate": Tier.SENSITIVE,
    "fs.write": Tier.SENSITIVE,
}
"""The lowest tier a user's plugin may declare while holding a scope (F10 §6).

A tier is the author's word for how much a tool can do; the scope is what it can
do. A shutdown declared T0 would run without a question.
"""


def tier_problems(manifest: Manifest) -> list[str]:
    """Tools that call themselves safer than what their plugin may touch.

    Every tool, not the ones that look as if they use the scope: any of a
    plugin's tools can, so a plugin with one dangerous scope and one harmless
    tool is two plugins.
    """
    held = {
        scope: MINIMUM_TIERS[base]
        for scope in manifest.permissions
        if (base := scope.split(":", 1)[0]) in MINIMUM_TIERS
    }
    if not held:
        return []
    scope, least = max(held.items(), key=lambda item: item[1])
    return [
        f"{tool.name} says it is {tool.tier.label}, but this plugin may use {scope}, "
        f"which needs {least.label} or above"
        for tool in manifest.tools
        if tool.tier < least
    ]


def _permission_problems(permissions: list[str]) -> list[str]:
    problems: list[str] = []
    for scope in permissions:
        base = scope.split(":", 1)[0]
        parameterised = base in {"net", "fs.read", "fs.write"}
        if scope not in SCOPES and not (parameterised and ":" in scope):
            # A scope the Guard does not know is a scope nobody enforces, and
            # a typo in a manifest would otherwise read as a permission that
            # was never granted or never checked.
            problems.append(f"{scope} is not a permission scope")
    return problems


def _phrase(raw: object) -> Phrase:
    """One `phrases` entry: a wording, or a wording with its arguments.

    Anything unusable becomes an empty wording, which `_phrase_problems` has
    already reported: a manifest is rejected as a whole, with every problem
    listed, rather than raising at the first bad entry.
    """
    if isinstance(raw, str):
        return Phrase(say=raw)
    if isinstance(raw, Mapping):
        arguments = raw.get("args", {})
        return Phrase(
            say=str(raw.get("say", "")),
            arguments=dict(arguments) if isinstance(arguments, Mapping) else {},
        )
    return Phrase(say="")


def _phrase_problems(raw: object, *, tool: str, params: dict[str, Any]) -> list[str]:
    """Everything wrong with a tool's phrases.

    The argument a wording carries is checked against the tool's own parameters
    here, at load, for the same reason the Guard checks a call: a manifest
    saying `key = "nexT"` for an enum of four values would otherwise route a
    wording to a call that fails every time somebody says it (T2.42).
    """
    problems: list[str] = []
    if not isinstance(raw, list):
        return [f"{tool} declares phrases that are not a list"]
    for entry in raw:
        if isinstance(entry, str):
            continue
        if not isinstance(entry, Mapping):
            problems.append(f"a phrase of {tool} is neither a wording nor a table")
            continue
        said = str(entry.get("say", "")).strip()
        if not said:
            problems.append(f"a phrase table of {tool} has no `say`")
            continue
        arguments = entry.get("args", {})
        if not isinstance(arguments, Mapping):
            problems.append(f"the phrase {said!r} has an `args` that is not a table")
            continue
        for argument, value in arguments.items():
            if argument not in params:
                problems.append(f"the phrase {said!r} sets {argument}, which {tool} does not take")
                continue
            if isinstance(value, str) and _SLOT.search(value):
                # A value built from a slot of the same phrase. Its type is
                # whatever the captured words are; the schema check sees the
                # finished string.
                continue
            try:
                validate_arguments({argument: params[argument]}, {argument: value})
            except (SchemaError, ValidationError) as error:
                problems.append(f"the phrase {said!r} sets {argument}: {error}")
    return problems


def _ask_problems(ask: str, *, tool: str, params: dict[str, Any]) -> list[str]:
    """Everything wrong with the line a confirmation shows for this tool."""
    problems: list[str] = []
    for slot in _SLOT.findall(ask):
        declaration = params.get(slot)
        if not isinstance(declaration, Mapping):
            problems.append(f"the `ask` of {tool} names {slot}, which {tool} does not take")
        elif declaration.get("sensitive", False):
            problems.append(f"the `ask` of {tool} names {slot}, which is sensitive")
    return problems


def _tool_from(entry: dict[str, Any]) -> tuple[ToolDeclaration | None, list[str]]:
    """One `[[tools]]` entry, and everything wrong with it."""
    problems: list[str] = []

    name = str(entry.get("name", "")).strip()
    if not name:
        return None, ["a tool has no name"]

    description = str(entry.get("description", "")).strip()
    if not description:
        # `02-architecture.md` §4: tool descriptions feed the LLM. A tool with
        # no description is a tool the brain cannot choose between.
        problems.append(f"{name} has no description")

    tier_value = entry.get("risk_tier", 0)
    if tier_value not in {tier.value for tier in Tier}:
        problems.append(f"{name} declares risk tier {tier_value!r}")
        return None, problems

    params = dict(entry.get("params", {}))
    for parameter_name, declaration in params.items():
        try:
            Parameter.declared(parameter_name, declaration)
        except SchemaError as error:
            problems.append(str(error))

    problems.extend(_phrase_problems(entry.get("phrases", []), tool=name, params=params))

    ask = str(entry.get("ask", "")).strip()
    problems.extend(_ask_problems(ask, tool=name, params=params))

    return (
        ToolDeclaration(
            name=name,
            description=description,
            tier=Tier(tier_value),
            undoable=bool(entry.get("undoable", False)),
            phrases=tuple(_phrase(raw) for raw in entry.get("phrases", [])),
            params=params,
            refuse_when_untrusted=bool(entry.get("refuse_when_untrusted", False)),
            instead=str(entry["instead"]).strip() if entry.get("instead") else None,
            outside_effect=bool(entry.get("outside_effect", False)),
            ask=ask or None,
        ),
        problems,
    )


def _core_problem(declared: object, core: str) -> tuple[tuple[int, int, int], str | None]:
    """The `min_core_version` field, and what is wrong with it."""
    if declared is None:
        # Not required: a plugin that makes no claim is read as working on
        # this one, which is what every plugin written before the field did.
        return (0, 0, 0), None
    try:
        needed = as_numbers(str(declared))
    except ValueError as error:
        return (0, 0, 0), f"min_core_version: {error}"
    if needed > as_numbers(core):
        return needed, f"it needs core {declared!s} and this core is {core}"
    return needed, None


def read_manifest(folder: Path, *, core: str | None = None, raw: bytes | None = None) -> Manifest:
    """Read and validate the manifest in a plugin folder.

    Args:
        folder: The folder holding `plugin.toml`.
        core: The running core's version. Injected so a test can check the
            comparison rather than the machine it runs on.
        raw: The manifest's bytes, when the caller has already read and
            checked them. Reading the file again would be reading a file that
            may have changed since.

    Raises:
        ManifestError: Anything wrong with it, with every problem listed.
    """
    path = folder / MANIFEST_NAME
    if raw is None:
        if not path.is_file():
            raise ManifestError(f"{folder.name} has no {MANIFEST_NAME}")
        raw = path.read_bytes()

    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise ManifestError(f"{path.name} is not valid TOML: {error}") from error

    problems: list[str] = []
    plugin_id = str(data.get("id", "")).strip()
    if not plugin_id:
        problems.append("the manifest needs an id")
    if plugin_id and plugin_id != folder.name:
        # The folder is what the user sees and what the Guard's grants are
        # keyed by; a mismatch would mean approving one plugin and running
        # another.
        problems.append(f"the id {plugin_id!r} does not match the folder {folder.name!r}")

    permissions = [str(scope) for scope in data.get("permissions", [])]
    problems.extend(_permission_problems(permissions))

    needs_core, core_problem = _core_problem(data.get("min_core_version"), core or core_version())
    if core_problem is not None:
        problems.append(core_problem)

    tools: list[ToolDeclaration] = []
    for entry in data.get("tools", []):
        declared, tool_problems = _tool_from(entry)
        problems.extend(tool_problems)
        if declared is not None:
            tools.append(declared)

    if not tools:
        problems.append("a plugin with no tools does nothing")

    if problems:
        raise ManifestError(f"{path}: " + "; ".join(problems))

    manifest = Manifest(
        id=plugin_id,
        name=str(data.get("name", plugin_id)),
        version=str(data.get("version", "0.0.0")),
        description=str(data.get("description", "")),
        permissions=tuple(permissions),
        tools=tuple(tools),
        folder=folder,
        min_core_version=needs_core,
    )
    # Building the rules validates every phrase, including ADR 0008's rule that
    # a phrase above T1 may not end in a slot. Done here so a bad phrase stops
    # the plugin from loading rather than surfacing on someone's first command,
    # and reported as a manifest problem because that is what it is.
    try:
        manifest.rules
    except RuleError as error:
        raise ManifestError(f"{path}: {error}") from error
    return manifest
