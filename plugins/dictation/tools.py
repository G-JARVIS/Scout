"""The `dictation` plugin: type what was said (T1.24).

`F5-talk-to-type.md`. Two things here are worth knowing.

**The clean-up is deterministic.** It can delete a filler, capitalise a letter
and add a mark at the end; it cannot substitute one word for another (§4.2, and
`scout.capabilities.cleanup`). Hinglish-to-English is a model call and is not
part of it (§4.5).

**An administrator window is reported, not worked around.** Windows refuses
input from a normal-privilege process to an elevated window, and
`04-security-privacy.md` says Scout never runs elevated. So the honest outcome
is to say what happened; F5 §4.4 names the code for it.
"""

from __future__ import annotations

from scout.capabilities.cleanup import clean_up
from scout.sdk import Context, Result, WindowChangedError


async def type_text(ctx: Context, text: str) -> Result:
    """Type a passage of text into whatever window has focus."""
    cleaned = clean_up(text)
    if not cleaned:
        return Result.failed("There was nothing to type", code="empty")

    try:
        await ctx.keyboard.type_text(cleaned)
    except WindowChangedError:
        return Result.failed(
            "The window you were in is not in front any more, so I typed nothing",
            code="window_changed",
        )
    except RuntimeError:
        # F5 §4.4: Windows refuses input to an elevated window from a normal
        # process, and Scout does not ask to be elevated.
        return Result.failed(
            "That window is running as administrator, so Windows will not let me type into it",
            code="admin_window_blocked",
        )
    except ValueError as error:
        return Result.failed(str(error), code="too_long")

    # The length, never the text: dictation is whatever the user was writing.
    return Result.ok("Typed that in", characters=len(cleaned))
