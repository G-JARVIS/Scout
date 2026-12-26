"""The phrases the rule router matches, and where they come from (T1.12).

A rule is one phrase a plugin declared for one of its tools, as
`02-architecture.md`'s manifest shows:

```toml
[[tools]]
name = "play"
phrases = ["play {query} on youtube", "youtube pe {query} chalao"]
```

Two things follow from that format, and both matter to the router.

**The phrases belong to the plugins, not to the router.** Scout does not keep a
central list of commands: a plugin brings its own, and uninstalling it takes
them away. The router is handed rules and never reaches for them, which is also
what keeps this module free of any dependency on the plugin host (T1.13).

**English and Hinglish sit in the same list.** "play {query} on youtube" and
"youtube pe {query} chalao" are two phrases for one tool, not a language
setting. Nothing here translates anything.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final

__all__ = [
    "OPEN_ENDED_TIER_LIMIT",
    "Rule",
    "RuleError",
    "Slot",
    "filled",
    "rules_from_manifest",
    "tokenise",
]


class RuleError(ValueError):
    """A phrase or a manifest that cannot become a rule."""


OPEN_ENDED_TIER_LIMIT: Final = 2
"""The tier at which a phrase may no longer end in a slot.

T0 and T1 are a search, an app launch, a volume: a slot that took too many
words makes them wrong, not dangerous. T2 and up are what the Guard confirms,
and a confirmation has to show the argument the user actually gave.
"""

_SLOT: Final = re.compile(r"\{([a-z_][a-z0-9_]*)\}")
# Both apostrophes: Whisper writes the curly one, a person typing in the
# command box writes the straight one, and "what's the time" has to tokenise
# the same way either way.
_WORD: Final = re.compile("[a-z0-9]+(?:['\u2019][a-z]+)?")


def tokenise(text: str) -> list[str]:
    """Split text into the words the matcher compares.

    Lower case, no punctuation, apostrophes kept inside a word so that
    "what's" stays one token: splitting it would make "what's the time" match
    a two-word phrase it has nothing to do with.
    """
    return _WORD.findall(text.lower())


@dataclass(frozen=True, slots=True)
class Slot:
    """A `{name}` in a phrase: the part the user fills in."""

    name: str
    position: int
    """Which token of the phrase it stands at."""


@dataclass(frozen=True, slots=True)
class Rule:
    """One phrase, for one tool.

    Args:
        plugin: The plugin that declared it, for the Guard and the log.
        tool: The tool to call on a match.
        phrase: The phrase as written in the manifest, slots included.
        risk_tier: What the Guard will check. Carried so that a routed call
            arrives at the Guard with the tier the manifest declared, rather
            than one the router guessed.
        params: The tool's parameter declarations, used to turn a captured
            slot into the type the tool wants.
        arguments: Arguments the phrase itself determines, whatever the user
            said. A workspace mode's trigger phrase has one -- "padhai mode"
            starts the mode called study, and the name cannot be read out of
            the words (T2.3) -- and so does any phrase a manifest writes in the
            `{ say = "...", args = { ... } }` form: "next song" means
            `media_key` with `key = "next"`, and the key is in the wording
            rather than in the words (T2.42). Captured slots win over these, so
            a phrase cannot quietly override what the user said.

            A value may name a slot of its own phrase, as `"{city} weather"`
            does: the captured words are put in its place. That is for the
            wordings where what the user says and what the tool takes are not
            the same string -- "pune ka weather batao" is a web search for
            "pune weather". A slot used only that way is not passed to the
            tool, which does not declare it.
    """

    plugin: str
    tool: str
    phrase: str
    risk_tier: int = 0
    params: dict[str, Any] = field(default_factory=dict)
    arguments: dict[str, Any] = field(default_factory=dict)

    @property
    def intent(self) -> str:
        """What `command.routed` reports: plugin and tool."""
        return f"{self.plugin}.{self.tool}"

    @property
    def tokens(self) -> tuple[str, ...]:
        """The phrase as tokens, with each slot kept as `{name}`."""
        return tuple(_phrase_tokens(self.phrase))

    @property
    def slots(self) -> tuple[Slot, ...]:
        return tuple(
            Slot(name=token[1:-1], position=index)
            for index, token in enumerate(self.tokens)
            if token.startswith("{")
        )

    @property
    def literal_tokens(self) -> tuple[str, ...]:
        return tuple(token for token in self.tokens if not token.startswith("{"))

    @property
    def template_slots(self) -> frozenset[str]:
        """Slot names used inside this rule's fixed arguments."""
        return frozenset(
            name
            for value in self.arguments.values()
            if isinstance(value, str)
            for name in _SLOT.findall(value)
        )

    def __post_init__(self) -> None:
        if not self.phrase.strip():
            raise RuleError("a rule needs a phrase")
        if not self.tool:
            raise RuleError(f"the phrase {self.phrase!r} names no tool")
        if not self.literal_tokens:
            # "{query}" alone matches every sentence ever spoken, at whatever
            # confidence, which would turn the rule route into a coin toss.
            raise RuleError(f"the phrase {self.phrase!r} is only slots, so it matches anything")
        if self.risk_tier >= OPEN_ENDED_TIER_LIMIT and self.tokens[-1].startswith("{"):
            # A phrase whose last token is a slot has nothing to stop the slot:
            # it takes every remaining word, so "delete {path}" turns "delete my
            # notes and then everything in downloads" into one enormous path.
            # For a T0 search that is a wrong query; for anything the Guard
            # would ask about, it is an argument the user did not say. So above
            # T1 a phrase has to end in words the author wrote, which bounds
            # the slot and lets the unaccounted-for-words penalty do its job.
            raise RuleError(
                f"the phrase {self.phrase!r} is tier {self.risk_tier} and ends in a slot, "
                "so the slot would take the rest of the sentence; "
                "put a word after it"
            )
        unknown = {slot.name for slot in self.slots} - set(self.params) - self.template_slots
        if unknown and self.params:
            raise RuleError(
                f"the phrase {self.phrase!r} fills {sorted(unknown)}, "
                f"which {self.tool} does not take"
            )
        absent = self.template_slots - {slot.name for slot in self.slots}
        if absent:
            # A template naming a slot the phrase does not have could only ever
            # produce the template itself, with a `{name}` left in it, as the
            # argument. Caught here rather than at the tool.
            raise RuleError(
                f"the phrase {self.phrase!r} builds an argument from "
                f"{sorted(absent)}, which it does not capture"
            )


def filled(value: object, captured: Mapping[str, str]) -> object:
    """A fixed argument with any `{slot}` of its own phrase put in.

    "{city} ka weather batao" sets `query` to `"{city} weather"`, which with
    "pune" captured is a search for "pune weather" (T2.42). `Rule` has already
    refused a template naming a slot the phrase does not capture, so every name
    here has words behind it.
    """
    if not isinstance(value, str):
        return value
    return _SLOT.sub(lambda found: captured.get(found.group(1), ""), value)


def _phrase_tokens(phrase: str) -> list[str]:
    """Tokens of a phrase, keeping `{slot}` markers whole."""
    tokens: list[str] = []
    position = 0
    for match in _SLOT.finditer(phrase):
        tokens.extend(tokenise(phrase[position : match.start()]))
        tokens.append(f"{{{match.group(1)}}}")
        position = match.end()
    tokens.extend(tokenise(phrase[position:]))
    return tokens


def rules_from_manifest(manifest: dict[str, Any]) -> list[Rule]:
    """Read every phrase out of one plugin manifest.

    Args:
        manifest: A parsed `plugin.toml`, in the shape `02-architecture.md`
            specifies.

    Raises:
        RuleError: The manifest has no id, or a tool has no name. A manifest
            with no phrases at all is not an error: a plugin may offer tools
            that only the brain route ever calls.
    """
    plugin = str(manifest.get("id", "")).strip()
    if not plugin:
        raise RuleError("a manifest needs an id")

    rules: list[Rule] = []
    for tool in manifest.get("tools", []):
        name = str(tool.get("name", "")).strip()
        if not name:
            raise RuleError(f"a tool in {plugin} has no name")
        params = dict(tool.get("params", {}))
        tier = int(tool.get("risk_tier", 0))
        for phrase in tool.get("phrases", []):
            said, arguments = _said_and_arguments(phrase, tool=name, plugin=plugin)
            rules.append(
                Rule(
                    plugin=plugin,
                    tool=name,
                    phrase=said,
                    risk_tier=tier,
                    params=params,
                    arguments=arguments,
                )
            )
    return rules


def _said_and_arguments(phrase: object, *, tool: str, plugin: str) -> tuple[str, dict[str, Any]]:
    """One `phrases` entry, in either form the manifest allows.

    A plain string is a wording whose slots are its arguments. A table is a
    wording plus the arguments the wording itself determines (T2.42):

        { say = "next song", args = { key = "next" } }

    Some wordings carry no slot and still mean a particular argument -- "next
    song" is `media_key` with `key = "next"`, and there is nowhere in those two
    words for the key to come from. Before this, such a phrase routed to the
    tool with no arguments at all and the call was refused by the schema check
    a moment later, which looked like the tool being broken.
    """
    if isinstance(phrase, str):
        return phrase, {}
    if not isinstance(phrase, Mapping):
        raise RuleError(f"a phrase of {plugin}.{tool} is neither a wording nor a table")
    said = str(phrase.get("say", "")).strip()
    if not said:
        raise RuleError(f"a phrase table of {plugin}.{tool} has no `say`")
    arguments = phrase.get("args", {})
    if not isinstance(arguments, Mapping):
        raise RuleError(f"the phrase {said!r} has an `args` that is not a table")
    return said, dict(arguments)
