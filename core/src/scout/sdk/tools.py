"""Declaring a tool (T1.13).

`02-architecture.md` §4:

```python
@tool("play")
async def play(ctx: Context, query: str) -> Result:
```

The decorator records what the function is; it does not wrap it, check
anything, or call it. Everything that decides whether a call may happen — the
permission check, the risk tier, the confirmation, the argument check — belongs
to the Guard and the dispatcher, where it is one reviewed implementation rather
than one per plugin. A decorator that enforced its own rules would be a second
Guard that nobody audits.

What it does do is tie the function to the manifest. A tool whose code and
manifest disagree — a declared parameter the function does not take, a function
argument nothing declared — is caught when the plugin loads rather than when
someone says the words.
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from types import ModuleType
from typing import TYPE_CHECKING, Any, Final, ParamSpec, TypeVar

from scout.sdk.result import Result

if TYPE_CHECKING:
    pass

__all__ = [
    "ATTRIBUTE",
    "ToolFunction",
    "ToolSpec",
    "ToolSpecError",
    "tool",
    "tools_in",
]

ATTRIBUTE: Final = "__scout_tool__"
"""Where the spec is kept on the decorated function."""

P = ParamSpec("P")
R = TypeVar("R")

ToolFunction = Callable[..., Awaitable[Result]]


class ToolSpecError(ValueError):
    """A tool the core cannot load."""


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """What the decorator recorded about one tool."""

    name: str
    function: ToolFunction
    parameters: tuple[str, ...]
    """The function's own arguments, in order, without `ctx`."""

    @property
    def doc(self) -> str:
        """The description the brain is given, from the docstring.

        `02-architecture.md` §4: "the tool `description` fields feed the LLM".
        The manifest carries a description too; this is what the code says,
        and the loader checks they are both there.
        """
        return inspect.getdoc(self.function) or ""

    def accepts(self, arguments: dict[str, Any]) -> bool:
        return set(arguments) <= set(self.parameters)


def tool(name: str) -> Callable[[Callable[P, Awaitable[Result]]], Callable[P, Awaitable[Result]]]:
    """Mark a coroutine as the implementation of a declared tool.

    Args:
        name: The tool's name, matching its `[[tools]]` entry in the manifest.

    Raises:
        ToolSpecError: The function is not a coroutine, has no `ctx` first
            argument, or has no name to match.
    """
    if not name.strip():
        raise ToolSpecError("a tool needs a name")

    def mark(function: Callable[P, Awaitable[Result]]) -> Callable[P, Awaitable[Result]]:
        if not inspect.iscoroutinefunction(function):
            # Everything the core does with a tool is awaited, and a blocking
            # tool would stall the event loop that is also running capture.
            raise ToolSpecError(f"{name} must be an async function")

        signature = inspect.signature(function)
        arguments = list(signature.parameters)
        if not arguments or arguments[0] != "ctx":
            raise ToolSpecError(f"{name} must take ctx as its first argument")

        for parameter in list(signature.parameters.values())[1:]:
            if parameter.kind in {parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD}:
                # *args hides which arguments a tool really takes, and the
                # manifest check below is the only thing standing between an
                # LLM's invented parameter and the function.
                raise ToolSpecError(f"{name} may not take *args or **kwargs")

        setattr(
            function,
            ATTRIBUTE,
            ToolSpec(name=name, function=function, parameters=tuple(arguments[1:])),
        )
        return function

    return mark


def tools_in(module: ModuleType) -> dict[str, ToolSpec]:
    """Every tool a plugin module declared, by name."""
    found: dict[str, ToolSpec] = {}
    for value in vars(module).values():
        spec = getattr(value, ATTRIBUTE, None)
        if isinstance(spec, ToolSpec):
            if spec.name in found:
                raise ToolSpecError(f"{spec.name} is declared twice in {module.__name__}")
            found[spec.name] = spec
    return found
