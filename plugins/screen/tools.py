"""The `screen` plugin: the active window, and a picture of it (T2.11).

`F12-explain-screen.md` §4.3 and §4.4. What is *not* here is the point of the
file:

- **The tool does not send the picture; it hands it over.** `Result.gathered`
  puts the shot in front of the core's disclosure step, which shows the user
  the picture, names the provider and waits for a click (§4.2). Only then is
  it read and attached to a prompt, and only if that provider can be given one
  -- the plugin does not know which provider is configured and must not have to
  (T2.29).
- **The shot is still deleted when the request ends.** The path travels in
  `shot` as well, which is the key the core cleans up; the tool does not delete
  its own file, because the preview the user is meant to see happens after the
  tool returns.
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
    return Result.gathered(
        (
            f"I took a {shot.width} by {shot.height} picture of {what}. "
            "The user will be asked before it is sent anywhere."
        ),
        source="screen",
        label=f"a picture of {what}",
        # Handed over, not sent: the core asks first, and attaches it only to a
        # provider that can read one.
        image=str(shot.path),
        # The same path again, under the key the core deletes when the request
        # ends. Two keys because they answer different questions -- "ask about
        # this" and "delete this" -- and a shot that was refused still has to
        # go.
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
