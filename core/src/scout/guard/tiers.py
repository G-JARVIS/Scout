"""Risk tiers, and what each one requires (T1.14).

ADR 0004's table, as code:

| Tier | Meaning | Rule |
| --- | --- | --- |
| T0 | Read or informational | Runs |
| T1 | Local and reversible | Runs; logged with undo where possible |
| T2 | Sensitive or sends data out | Voice "yes" or a click |
| T3 | Destructive or hard to undo | Click or typed confirmation |
| T4 | Never allowed | Refused |

A tier is declared by the tool in its manifest. The Guard reads it there and
nowhere else: a tier the core inferred from a tool's name would be a tier an
author could dodge by renaming the tool.
"""

from __future__ import annotations

from enum import IntEnum, StrEnum
from typing import Final

__all__ = [
    "CONFIRMATION_FOR",
    "SPOKEN_YES",
    "Confirmation",
    "Tier",
    "accepts",
]


class Tier(IntEnum):
    """How much a tool can do, as declared in its manifest.

    An `IntEnum` because the rule that matters most is a comparison — "any T2
    or above in a turn with untrusted content" — and that should read as
    `tier >= Tier.SENSITIVE` rather than a set membership someone can forget to
    extend when a tier is added.
    """

    READ = 0
    REVERSIBLE = 1
    SENSITIVE = 2
    DESTRUCTIVE = 3
    FORBIDDEN = 4

    @property
    def label(self) -> str:
        return f"T{self.value}"


class Confirmation(StrEnum):
    """What the user has to do before a call runs.

    `NONE` is not "no confirmation was needed" in the log — it is recorded as
    the confirmation kind, so a T0 call and a T3 call that was clicked are
    distinguishable forever after (`06-data-model.md`, `actions.confirmation`).
    """

    NONE = "none"
    VOICE_OR_CLICK = "voice_or_click"
    """T2: a spoken yes or a click on the overlay."""

    CLICK_OR_TYPED = "click_or_typed"
    """T3: a click, or typed words for the worst of them. A spoken yes is not
    enough — `04-security-privacy.md` §3 lists "someone else in the room" as a
    threat, and a voice in a room is not proof of who is in it."""

    REFUSED = "refused"
    """T4: nothing to confirm. The answer is no."""


ACCEPTED: Final[dict[Confirmation, tuple[str, ...]]] = {
    Confirmation.NONE: (),
    Confirmation.VOICE_OR_CLICK: ("voice", "click"),
    Confirmation.CLICK_OR_TYPED: ("click", "typed"),
    Confirmation.REFUSED: (),
}
"""Which answers each confirmation accepts, and no others.

Empty for `NONE` and `REFUSED` on purpose: there was no question, so there is
no answer, and `PluginHost.call_confirmed` reads this to decide whether an
answer counts. A permissive default here would accept a confirmation for
exactly the calls that never asked for one.
"""


def accepts(confirmation: Confirmation) -> tuple[str, ...]:
    """The confirmation kinds that answer this question.

    One list, read by three callers that would otherwise each keep their own:
    the panel's `accepts` field (`05-ipc-protocol.md`), the core's check before
    it runs a confirmed call, and the tests for both. `04-security-privacy.md`
    §3 is clear that a spoken yes is not enough for T3 -- and a drawing of two
    buttons is not what makes that true.
    """
    return ACCEPTED[confirmation]


CONFIRMATION_FOR: Final[dict[Tier, Confirmation]] = {
    Tier.READ: Confirmation.NONE,
    Tier.REVERSIBLE: Confirmation.NONE,
    Tier.SENSITIVE: Confirmation.VOICE_OR_CLICK,
    Tier.DESTRUCTIVE: Confirmation.CLICK_OR_TYPED,
    Tier.FORBIDDEN: Confirmation.REFUSED,
}

SPOKEN_YES: Final = frozenset(
    {
        "yes",
        "yeah",
        "yep",
        "yup",
        "sure",
        "ok",
        "okay",
        "go ahead",
        "do it",
        "confirm",
        "haan",
        "haan ji",
        "ha",
        "theek hai",
        "kar do",
        "karo",
        "bilkul",
    }
)
"""What counts as a spoken yes, English and Hinglish.

Deliberately a list of whole answers rather than a search for "yes" inside a
sentence: "yes but not the second one" is not a yes, and neither is "I did not
say yes". Anything not in this list is treated as a no, because the failure
that matters is confirming something the user did not confirm.
"""
