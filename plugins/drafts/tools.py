"""The `drafts` plugin: write it, never send it (T2.14).

`F13-drafts.md`. Three things here are worth knowing.

**There is no send tool, and that is the feature.** §2 puts sending out of
scope in the strongest terms available to a spec -- no mail account, no SMTP,
no token, "no 'send it for me' tool at any tier" -- because a draft the user
reads before sending is recoverable and a sent mail is not. What this plugin
does is deliver a draft to somewhere the user can see it.

**One declared tier, which is the higher of the two.** §6 gives the clipboard
path T1 and the window path T2, and says "the higher of the two governs a given
call". A manifest declares one tier per tool and the Guard reads it before the
call, so the choice is between declaring the higher one and asking the plugin
at call time what tier it thinks this call is -- which would be a second Guard,
in the place least able to be audited. T2 it is. The clipboard path is
confirmed as well, which §4.4 asks for anyway, and which is also what makes the
whole draft visible before either path: the confirmation carries the arguments,
so a confirmed call is a read draft (§4.5).

**Which destination is the brain's to choose.** §4.2 wants the window when the
user is composing there, and the window title is already in the brain's prompt
(`03-command-pipeline.md`: the model is given the active window title). Reading
that title here instead would mean granting this plugin `screen.capture`, and a
plugin that may take screenshots in order to read a title is a worse trade than
a destination the model gets wrong now and then. Left out, the destination is
the clipboard, because a draft on the clipboard is a draft nobody loses (§3).
"""

from __future__ import annotations

from typing import Final

from scout.capabilities.cleanup import presses_a_key
from scout.sdk import Context, Result, WindowChangedError

CLIPBOARD: Final = "clipboard"
WINDOW: Final = "window"

SUBMITTING: Final = "\r\n\t"
"""What a compose window reads as "send this now" or "move to the next field".

F13 §6: "Typed text is never followed by Enter or Tab: a draft must not submit
itself." Stripped from the end only: the newlines inside a mail are the mail, and
a draft that has any is delivered by the clipboard, where they stay newlines.
"""


async def write_draft(ctx: Context, text: str, destination: str | None = None) -> Result:
    """Put a draft where the user can read, edit and send it themselves."""
    draft = text.strip(SUBMITTING + " ")
    if not draft:
        return Result.failed("There was nothing to put anywhere", code="empty")

    where = destination or CLIPBOARD
    if where == WINDOW:
        if presses_a_key(draft):
            return await _onto_the_clipboard(
                ctx, draft, why="Typing it would press Enter part way through, so I did not. "
            )
        return await _into_the_window(ctx, draft)
    if where != CLIPBOARD:
        # The schema's enum rejects anything else before the tool is reached,
        # so this is the answer to a destination added to the manifest and not
        # to this file -- never a value the model invented.
        return Result.failed(
            f"I do not know how to put a draft {where}", code="unknown_destination"
        )
    return await _onto_the_clipboard(ctx, draft)


async def _onto_the_clipboard(ctx: Context, draft: str, *, why: str = "") -> Result:
    try:
        await ctx.clipboard.write(draft)
    except RuntimeError as error:
        return Result.failed(f"I could not reach the clipboard: {error}", code="clipboard_error")

    # The length and the destination, never the draft: a draft is the user's
    # own correspondence and §7 keeps it out of the logs and the database.
    return Result.ok(
        f"{why}The draft is on your clipboard. Paste it where you want it and send it yourself.",
        destination=CLIPBOARD,
        characters=len(draft),
    )


async def _into_the_window(ctx: Context, draft: str) -> Result:
    try:
        await ctx.keyboard.type_text(draft)
    except WindowChangedError:
        # §3: nothing is lost. The user agreed to have this draft delivered.
        return await _onto_the_clipboard(
            ctx, draft, why="The window you were in is not in front any more. "
        )
    except RuntimeError:
        # The same answer dictation gives: Windows refuses input to an elevated
        # window from a normal process, and Scout does not ask to be elevated.
        return Result.failed(
            "That window is running as administrator, so Windows will not let me type into it",
            code="admin_window_blocked",
        )
    except ValueError as error:
        return Result.failed(str(error), code="too_long")

    return Result.ok(
        "I typed the draft into the window in front. Read it before you send it.",
        destination=WINDOW,
        characters=len(draft),
    )
