"""The `clipboard` plugin: read what is on the clipboard (T2.10).

One tool, and the interesting line in it is `Result.gathered`: the text goes
into the result's data, not its message, so that nothing is sent anywhere
before the user has seen a preview and said yes (`F12-explain-screen.md` §4.2).

The clipboard is somebody else's text -- a web page, an email, a message from a
friend -- which is why the source is recorded as `clipboard`. The Guard's rule
follows from that: once this has run, anything T2 or above in the same turn
needs a click, whatever the text asks for (ADR 0004).
"""

from __future__ import annotations

from scout.sdk import Context, Result


async def read_clipboard(ctx: Context) -> Result:
    """Read the text on the clipboard."""
    try:
        text = await ctx.clipboard.read()
    except RuntimeError as error:
        return Result.failed(f"I could not read the clipboard: {error}", code="clipboard_error")

    if not text.strip():
        # An image, a file list, or nothing at all. F12 §4.1: say which.
        return Result.failed(
            "There is no text on the clipboard. Copy something first.", code="empty"
        )

    return Result.gathered(
        f"I read {len(text)} characters from the clipboard.",
        text=text,
        source="clipboard",
        label="the clipboard",
    )
