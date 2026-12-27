"""The plugin SDK: what a plugin imports (T1.13).

`02-architecture.md` §4 writes a whole plugin as:

```python
from scout.sdk import tool, Context, Result


@tool("play")
async def play(ctx: Context, query: str) -> Result:
    url = ctx.web.search_url("youtube", query)
    await ctx.browser.open(url)
    return Result.ok(f"Playing {query} on YouTube")
```

Three names, and nothing else a plugin needs. The decorator records; the Guard
decides; the dispatcher calls. A plugin contains no permission check of its
own, because a check a plugin performs is a check a plugin can skip.
"""

from __future__ import annotations

from scout.sdk.context import (
    SCOPES,
    AimedKeyboard,
    Apps,
    Audio,
    Browser,
    Capabilities,
    Clipboard,
    Context,
    Display,
    FileChanges,
    FileLine,
    FileProblemError,
    Files,
    Keyboard,
    Media,
    Memories,
    MemoryLine,
    Modes,
    PermissionDeniedError,
    Power,
    Screen,
    Shot,
    WindowChangedError,
    context_for,
)
from scout.sdk.result import DETAIL, Result, ResultError
from scout.sdk.schema import (
    FORMATS,
    KINDS,
    MAX_STRING,
    SchemaError,
    ValidationError,
    validate_arguments,
)
from scout.sdk.tools import ToolSpec, ToolSpecError, tool, tools_in

__all__ = [
    "DETAIL",
    "FORMATS",
    "KINDS",
    "MAX_STRING",
    "SCOPES",
    "AimedKeyboard",
    "Apps",
    "Audio",
    "Browser",
    "Capabilities",
    "Clipboard",
    "Context",
    "Display",
    "FileChanges",
    "FileLine",
    "FileProblemError",
    "Files",
    "Keyboard",
    "Media",
    "Memories",
    "MemoryLine",
    "Modes",
    "PermissionDeniedError",
    "Power",
    "Result",
    "ResultError",
    "SchemaError",
    "Screen",
    "Shot",
    "ToolSpec",
    "ToolSpecError",
    "ValidationError",
    "WindowChangedError",
    "context_for",
    "tool",
    "tools_in",
    "validate_arguments",
]
