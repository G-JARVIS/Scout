"""The `browser` plugin: a task on a website, one confirmed step at a time (F20).

What may be done there is decided by the core's capability, not here: a plugin
is where a check gets forgotten.
"""

from __future__ import annotations

from scout.sdk import Context, Result
from scout.sdk.context import BrowserProblemError


async def open_page(ctx: Context, url: str) -> Result:
    """Open a page in Scout's browser window."""
    try:
        site = await ctx.automation.act("open_page", {"url": url})
    except BrowserProblemError as error:
        return Result.failed(str(error), code=error.code)
    return Result.ok(f"Opened {site}")


async def read_page(ctx: Context) -> Result:
    """Read the page's text."""
    try:
        text = await ctx.automation.act("read_page", {})
    except BrowserProblemError as error:
        return Result.failed(str(error), code=error.code)
    if not text.strip():
        return Result.failed("That page has no text I can read.", code="empty")
    return Result.gathered(
        f"I read {len(text)} characters from the page.",
        text=text,
        source="web",
        label="the web page",
    )


async def click(ctx: Context, label: str) -> Result:
    """Press a link or a button."""
    return await _step(ctx, "click", f"Clicked {label}", label=label)


async def fill(ctx: Context, label: str, text: str) -> Result:
    """Type into a field."""
    return await _step(ctx, "fill", f"Filled in {label}", label=label, text=text)


async def submit_form(ctx: Context, label: str) -> Result:
    """Send a form."""
    return await _step(ctx, "submit_form", "Sent the form", label=label)


async def _step(ctx: Context, tool: str, done: str, **arguments: str) -> Result:
    try:
        await ctx.automation.act(tool, arguments)
    except BrowserProblemError as error:
        return Result.failed(str(error), code=error.code)
    return Result.ok(done)
