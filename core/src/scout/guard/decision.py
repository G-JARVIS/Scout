"""What the Guard decided, and why (T1.14).

Every tool call produces one of these, and `06-data-model.md` writes it to the
append-only `actions` log with the confirmation kind and the outcome. The
reason string is written for a person reading that log a week later, not for a
test to match on.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from scout.guard.tiers import Confirmation, Tier

__all__ = ["Outcome", "Verdict"]


class Outcome(StrEnum):
    """What the Guard did with a call."""

    ALLOWED = "allowed"
    """It may run now."""

    NEEDS_CONFIRMATION = "needs_confirmation"
    """It may run once the user says so. The call is held, not dropped."""

    REFUSED = "refused"
    """It may not run at all: a missing permission, a T4 tool, arguments that
    do not fit the schema, or a target outside what was granted."""


@dataclass(frozen=True, slots=True)
class Verdict:
    """One Guard decision."""

    outcome: Outcome
    tier: Tier
    confirmation: Confirmation
    reason: str
    plugin: str = ""
    tool: str = ""
    untrusted_turn: bool = False
    problems: tuple[str, ...] = field(default_factory=tuple)
    """Every reason it was refused, where there is more than one."""

    refused_as_untrusted: bool = False
    """Refused only because of what the turn had read.

    The call itself was in order: granted, well formed, allowed in this mode. So
    it may be put to the user in some other form, which a call refused for any
    other reason may not (ADR 0011)."""

    window: int | None = None
    """Which window was in front when the user was asked, for a call that types.

    Put there by the host, not decided by the Guard: 0 when there was none, and
    None when it was not noted."""

    site: str = ""
    """Where a browser step would act, for the question (F20 §4.6).

    Put there by the host, like the window above, as is what follows."""

    listed: tuple[tuple[str, str], ...] = ()
    """The final value of every field of a form about to be sent."""

    ends_task: bool = False
    """Refused, and there is no point in trying another step (F20 §4.8)."""

    @property
    def allowed(self) -> bool:
        return self.outcome is Outcome.ALLOWED

    @property
    def needs_confirmation(self) -> bool:
        return self.outcome is Outcome.NEEDS_CONFIRMATION

    def as_log_fields(self) -> dict[str, Any]:
        """INFO-safe: never the arguments, which is where the content is."""
        return {
            "outcome": str(self.outcome),
            "plugin": self.plugin,
            "tool": self.tool,
            "risk_tier": self.tier.label,
            "confirmation": str(self.confirmation),
            "untrusted_turn": self.untrusted_turn,
            "reason": self.reason,
        }
