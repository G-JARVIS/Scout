"""Checking a tool's arguments against what it declared (T1.16).

**Reject, never coerce.** A tool declares its parameters in its manifest, and
anything that does not fit is refused rather than converted. The reason is the
threat model, not tidiness: arguments reach a tool from two places, the rule
router and an LLM, and `04-security-privacy.md` treats both as untrusted. A
validator that coerces is a validator that turns something the tool did not
expect into something it accepts — "30 percent" into 30, a list into a string,
`{"path": {"nested": "value"}}` into its text. Each of those is a tool running
on an argument nobody gave it.

The one conversion Scout does make is in the router, not here: "thirty" becomes
30 where the manifest says the parameter is a number, because the phrase the
plugin wrote said that slot is a number (ADR 0008). That is declared, visible
and bounded. This module is what the result then has to satisfy, which is why
the router leaves what it cannot read as words rather than guessing a zero.

The declaration format is the manifest's, from `02-architecture.md` §4:

```toml
[tools.params]
query = { type = "string", maxLength = 200 }
```
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final

__all__ = [
    "FORMATS",
    "KINDS",
    "MAX_WORDS",
    "SchemaError",
    "ValidationError",
    "validate_arguments",
]

FORMATS: Final = ("url",)
"""Extra shapes a string can be required to have.

Only `url`, because `04-security-privacy.md` §4 and ADR 0004 make one specific
promise about one specific shape: "URLs must be **`http(s)`**". Enforcing that
here rather than in whichever capability happens to open the URL is the
difference between a rule and a habit — a second browser implementation, a test
double or a future plugin API would each have to remember the habit, and the
first one that forgets is the one that opens `file:///C:/Windows`.
"""

KINDS: Final = ("string", "integer", "number", "boolean")
"""What a parameter may be.

Deliberately short. An object or an array as a tool argument is a shape the
Guard would have to look inside to confirm anything about, and nothing in v0.1
needs one.
"""

MAX_STRING: Final = 2000
"""The longest any string argument may be, whatever the manifest says.

`F6-open-and-search.md` caps a URL at 2000 characters, which is the largest
single value v0.1 has. A plugin that declares more than this has declared
something the Guard cannot show a user in a confirmation.
"""


MAX_WORDS: Final = 12
"""The most spoken words a parameter may claim from one slot.

A phrase slot says `maxWords` when four -- the router's default for a slot that
holds a *name* -- is too few for it: a search query or a song title. Past a
dozen it is a sentence, and a sentence is the brain's (T2.35).
"""


class SchemaError(ValueError):
    """A declaration that is not a usable schema. The plugin's fault."""


class ValidationError(ValueError):
    """Arguments that do not fit the declaration.

    Carries every problem rather than the first, so a tool call that is wrong
    in three ways says so once.
    """

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True, slots=True)
class Parameter:
    """One declared parameter."""

    name: str
    kind: str
    required: bool = True
    max_length: int | None = None
    max_words: int | None = None
    """How many spoken words this parameter's slot may take (T2.35).

    Only the router reads it; it is not a constraint on the value, which is
    what `max_length` is for. A tool declares it to say "this slot holds a
    phrase, not a name".
    """
    shape: str = ""
    """A `format` from `FORMATS`, where the manifest declared one."""
    minimum: int | float | None = None
    maximum: int | float | None = None
    choices: tuple[str, ...] = ()
    sensitive: bool = False
    """Whether the value is masked wherever it is written down.

    `04-security-privacy.md` §9 left open how a field is marked sensitive, and
    this is the answer (ADR 0009): a flag in the manifest. Not a name pattern,
    because a pattern that matches `password` misses `pw`, and not an SDK type,
    because the person reviewing what a plugin may do reads the manifest.
    """

    @classmethod
    def declared(cls, name: str, declaration: object) -> Parameter:
        if not isinstance(declaration, dict):
            raise SchemaError(
                f"{name} must be declared as a table, not {type(declaration).__name__}"
            )
        kind = declaration.get("type")
        if kind not in KINDS:
            raise SchemaError(f"{name} has type {kind!r}; expected one of {', '.join(KINDS)}")
        max_length = declaration.get("maxLength")
        if max_length is not None and (not isinstance(max_length, int) or max_length > MAX_STRING):
            raise SchemaError(f"{name} declares maxLength {max_length}, over the {MAX_STRING} cap")
        max_words = declaration.get("maxWords")
        if max_words is not None and (
            isinstance(max_words, bool)
            or not isinstance(max_words, int)
            or not 1 <= max_words <= MAX_WORDS
        ):
            # Validated rather than ignored: an unread key here reads as a
            # limit that was raised, and the slot would quietly stay at four.
            raise SchemaError(f"{name} declares maxWords {max_words}, outside 1 to {MAX_WORDS}")
        choices = declaration.get("enum", ())
        if choices and kind != "string":
            raise SchemaError(f"{name} declares enum on a {kind}")
        shape = declaration.get("format", "")
        if shape and shape not in FORMATS:
            raise SchemaError(
                f"{name} declares format {shape!r}; expected one of {', '.join(FORMATS)}"
            )
        if shape and kind != "string":
            raise SchemaError(f"{name} declares format on a {kind}")
        return cls(
            name=name,
            kind=str(kind),
            required=not declaration.get("optional", False),
            max_length=max_length,
            max_words=max_words,
            shape=str(shape),
            minimum=declaration.get("minimum"),
            maximum=declaration.get("maximum"),
            choices=tuple(str(choice) for choice in choices),
            sensitive=bool(declaration.get("sensitive", False)),
        )


def validate_arguments(params: dict[str, Any], arguments: dict[str, Any]) -> dict[str, Any]:
    """Check arguments against a tool's declared parameters.

    Args:
        params: The manifest's `[tools.params]` table.
        arguments: What the router matched or the brain asked for.

    Returns:
        The arguments, unchanged. The return value exists so a caller reads
        as `validated = validate_arguments(...)` and cannot accidentally use
        the unchecked dict; nothing in it is converted.

    Raises:
        SchemaError: The declaration itself is unusable.
        ValidationError: The arguments do not fit it.
    """
    declared = {name: Parameter.declared(name, value) for name, value in params.items()}

    problems: list[str] = []
    for name in arguments:
        if name not in declared:
            # An argument nobody declared is the interesting case: it is what
            # an LLM inventing a parameter looks like.
            problems.append(f"{name} is not a parameter of this tool")
    for name, parameter in declared.items():
        if name not in arguments:
            if parameter.required:
                problems.append(f"{name} is required")
            continue
        problems.extend(_problems_with(parameter, arguments[name]))

    if problems:
        raise ValidationError(sorted(problems))
    return arguments


def _problems_with(parameter: Parameter, value: object) -> list[str]:
    if parameter.kind == "string":
        return _string_problems(parameter, value)
    if parameter.kind == "boolean":
        # `isinstance(True, int)` is true in Python, so booleans are checked
        # before numbers and the number check rejects them explicitly.
        if not isinstance(value, bool):
            return [f"{parameter.name} must be true or false, not {type(value).__name__}"]
        return []
    return _number_problems(parameter, value)


def _string_problems(parameter: Parameter, value: object) -> list[str]:
    name = parameter.name
    if not isinstance(value, str):
        return [f"{name} must be a string, not {type(value).__name__}"]

    problems: list[str] = []
    limit = parameter.max_length or MAX_STRING
    if len(value) > limit:
        problems.append(f"{name} is {len(value)} characters, over the {limit} declared")
    if parameter.choices and value not in parameter.choices:
        problems.append(f"{name} must be one of {', '.join(parameter.choices)}")
    if parameter.shape == "url":
        problems.extend(_url_problems(name, value))
    return problems


def _url_problems(name: str, value: str) -> list[str]:
    """`04-security-privacy.md` §4: `http(s)` only.

    Not `file:`, not `javascript:`, not `ms-settings:` — and the check is a
    scheme allow-list rather than a block-list, because the list of schemes
    Windows will act on is long, grows with every installed application, and is
    not knowable from here.
    """
    scheme, separator, rest = value.partition(":")
    if not separator:
        return [f"{name} must be a full web address, starting with https://"]
    if scheme.lower() not in {"http", "https"}:
        return [f"{name} is a {scheme} address, and Scout only opens http and https"]
    if not rest.startswith("//") or not rest.removeprefix("//").split("/")[0]:
        return [f"{name} has no host"]
    return []


def _number_problems(parameter: Parameter, value: object) -> list[str]:
    name = parameter.name
    if isinstance(value, bool) or not isinstance(value, int | float):
        return [f"{name} must be a number, not {type(value).__name__}"]
    if parameter.kind == "integer" and not isinstance(value, int):
        return [f"{name} must be a whole number, not {value}"]

    problems: list[str] = []
    if parameter.minimum is not None and value < parameter.minimum:
        problems.append(f"{name} is {value}, under the minimum {parameter.minimum}")
    if parameter.maximum is not None and value > parameter.maximum:
        problems.append(f"{name} is {value}, over the maximum {parameter.maximum}")
    return problems
