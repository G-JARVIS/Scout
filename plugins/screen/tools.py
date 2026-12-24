"""The `screen` plugin: the active window, and a picture of it (T2.11).

`F12-explain-screen.md` §4.3 and §4.4. What is *not* here is the point of the
file:

- **The picture does not go to the model.** Scout's providers are text models;
  there is nothing honest to do with pixels yet. The shot is written to the
  cache folder and its path is returned so the shell can show it, and the core
  deletes it when the request ends -- the tool does not delete it, because the
  preview the user is meant to see happens after the tool returns. F12 §12
  records the gap and T2.29 is where sending an image belongs.
- **The window title does go to the model**, through `Result.gathered`, which
  means the user is asked first. Another application chose those words, so they
  are untrusted content like anything else read off this machine.
"""

from __future__ import annotations

from scout.sdk import Context, Result

SCOPES = ("window", "screen")


async def capture_screen(ctx: Context, scope: str = "window") -> Result:
    """Take a picture of the active window, or of the whole screen."""
    if scope not in SCOPES:
        return Result.failed(f"I can capture a window or the screen, not {scope}", code="bad_scope")

    try:
        shot = await ctx.screen.capture(scope)
    except RuntimeError as error:
        return Result.failed(f"I could not take a screenshot: {error}", code="screen_error")

    what = "the window" if shot.scope == "window" else "the screen"
    return Result.ok(
        (
            f"I took a {shot.width} by {shot.height} picture of {what}. "
            "I cannot read a picture, so ask them to copy the text if they want it explained."
        ),
        # The path is for the shell's preview and for the core's clean-up. It
        # is not the content: nothing here puts pixels in front of the model.
        shot=str(shot.path),
        width=shot.width,
        height=shot.height,
        scope=shot.scope,
    )


async def active_window(ctx: Context) -> Result:
    """Say which window is in front."""
    title = await ctx.screen.title()
    if not title:
        return Result.ok("Nothing is in front right now.")
    return Result.gathered(
        f"I read the title of the window in front, {len(title)} characters.",
        text=title,
        source="screen",
        label="the active window's title",
    )
