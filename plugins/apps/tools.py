"""The `apps` plugin: open an application by name (T1.21).

`F6-open-and-search.md` §4.2. The whole plugin is one tool, and the tool is
four lines: the resolving, the Start-menu index and the launching are the
core's `apps` capability, which exists once and is reviewed once.

What is here rather than there is the sentence the user hears when there is no
such application — which F6 requires to name what was not found rather than
open something else.
"""

from __future__ import annotations

from scout.sdk import Context, Result


async def open_app(ctx: Context, name: str) -> Result:
    """Open an application by name, for example Chrome or Notepad."""
    try:
        opened = await ctx.apps.launch(name)
    except LookupError:
        # F6 §4.2: name what was not found, never guess at something else.
        return Result.failed(
            f"I could not find an app called {name}", code="not_found", wanted=name
        )
    except OSError as error:
        return Result.failed(
            f"Windows would not start {name}: {error.strerror or error}", code="launch_failed"
        )
    return Result.ok(f"Opening {opened}", app=opened)
