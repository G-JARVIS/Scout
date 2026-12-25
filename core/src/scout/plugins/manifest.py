"""Reading and checking a `plugin.toml` (T1.21 to T1.24).

`02-architecture.md` §4's lifecycle: discover the folder, **validate the
manifest**, show the requested permissions, user approves, load. This module is
step two, and it is strict on purpose: everything after it — the router's
phrases, the Guard's tiers, the schema check — trusts what the manifest says,
so a manifest that is wrong in a way nobody notices is a hole in all three.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from scout.guard.tiers import Tier
from scout.router.rules import Rule, RuleError, rules_from_manifest
from scout.sdk.context import SCOPES
from scout.sdk.schema import Parameter, SchemaError

__all__ = ["MANIFEST_NAME", "Manifest", "ManifestError", "ToolDeclaration"]

MANIFEST_NAME = "plugin.toml"


class ManifestError(ValueError):
    """A manifest the core will not load."""


@dataclass(frozen=True, slots=True)
class ToolDeclaration:
    """One `[[tools]]` entry."""

    name: str
    description: str
    tier: Tier
    undoable: bool
    phrases: tuple[str, ...]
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
                        "phrases": list(tool.phrases),
                        "params": tool.params,
                    }
                    for tool in self.tools
                ],
            }
        )

    def tool(self, name: str) -> ToolDeclaration | None:
        return next((tool for tool in self.tools if tool.name == name), None)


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

    return (
        ToolDeclaration(
            name=name,
            description=description,
            tier=Tier(tier_value),
            undoable=bool(entry.get("undoable", False)),
            phrases=tuple(str(phrase) for phrase in entry.get("phrases", [])),
            params=params,
            refuse_when_untrusted=bool(entry.get("refuse_when_untrusted", False)),
            instead=str(entry["instead"]).strip() if entry.get("instead") else None,
        ),
        problems,
    )


def read_manifest(folder: Path) -> Manifest:
    """Read and validate the manifest in a plugin folder.

    Raises:
        ManifestError: Anything wrong with it, with every problem listed.
    """
    path = folder / MANIFEST_NAME
    if not path.is_file():
        raise ManifestError(f"{folder.name} has no {MANIFEST_NAME}")

    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as error:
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
