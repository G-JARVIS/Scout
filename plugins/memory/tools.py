"""Remembering, recalling and forgetting (F15, T2.17 and T2.19).

The rules are in `scout.memory`, not here: what may be saved, what must be
refused and what "the last hour" means are the same whether the request came
through a phrase, the brain or the panel. This file is the part that talks --
it turns a row into a sentence a person hears.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Literal

from scout.sdk import Context, Result

AN_HOUR = timedelta(hours=1)
MOST_READ_BACK = 5
"""How many lines are read back out loud. The same five the brain gets: a
spoken list longer than this is one nobody follows."""


async def remember(ctx: Context, content: str) -> Result:
    """Save one line about the user."""
    try:
        kept = await ctx.memory.remember(content, kind=_kind_of(content))
    except ValueError as error:
        # Includes the credential refusal, which is the message to repeat
        # verbatim: it is written for the user, not for a log.
        return Result.failed(f"I will not remember that: {error}", code="refused")
    return Result.ok(f"Remembered: {kept.content}", data={"memory_id": kept.id})


async def recall(ctx: Context, query: str = "") -> Result:
    """What is remembered that bears on this."""
    found = list(await ctx.memory.recall(query or "about me", limit=MOST_READ_BACK))
    if not found:
        return Result.ok("I have not been asked to remember anything about that.")
    lines = "; ".join(row.content for row in found[:MOST_READ_BACK])
    return Result.ok(
        f"Here is what I have: {lines}.",
        data={"ids": [row.id for row in found], "count": len(found)},
    )


async def forget(ctx: Context, what: str | None = None) -> Result:
    """Forget one memory, or everything from the last hour.

    With nothing to go on this is "forget the last hour" -- the phrase it is
    reached by, and the one §4.5 names. It says how many went, because a
    delete the user cannot see the size of is one they cannot check.
    """
    target = (what or "").strip()
    if not target or target.casefold() in _THE_LAST_HOUR:
        gone = await ctx.memory.forget_recent(AN_HOUR)
        if gone == 0:
            return Result.ok("There was nothing from the last hour to forget.")
        return Result.ok(
            f"Forgotten: {gone} {'thing' if gone == 1 else 'things'} from the last hour.",
            data={"count": gone},
        )

    if await ctx.memory.forget(target):
        return Result.ok("Forgotten.", data={"memory_id": target})
    return Result.failed("I could not find that memory, so nothing was forgotten.")


_THE_LAST_HOUR = frozenset(
    {"the last hour", "last hour", "pichle ek ghante", "pichle ek ghante ka sab"}
)
"""What the user says when they mean the window rather than one memory."""

_PREFERENCE_WORDS = (
    "i use",
    "i prefer",
    "my editor",
    "my favourite",
    "my favorite",
    "mera",
    "meri",
)


def _kind_of(content: str) -> Literal["preference", "fact"]:
    """`preference` or `fact`, from how the line reads (§4.1).

    A guess, and a cheap one: the kinds order nothing in v0.2 beyond what the
    panel shows, so a wrong guess costs a label and not an answer.
    """
    said = content.casefold()
    return "preference" if any(word in said for word in _PREFERENCE_WORDS) else "fact"
