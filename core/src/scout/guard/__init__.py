"""The Guard: permission checks, risk tiers, confirmations, untrusted content.

ADR 0004. The LLM proposes actions; this decides. It sits on the path of every
tool call, from the rule route as much as the brain route, and it is the only
module in the core that may say yes.
"""

from __future__ import annotations

from scout.guard.decision import Outcome, Verdict
from scout.guard.guard import MODES_PLUGIN, Guard, ToolCall, spoken_yes, typed_yes
from scout.guard.tiers import CONFIRMATION_FOR, SPOKEN_YES, Confirmation, Tier, accepts
from scout.guard.untrusted import SOURCES, Provenance, Source

__all__ = [
    "CONFIRMATION_FOR",
    "MODES_PLUGIN",
    "SOURCES",
    "SPOKEN_YES",
    "Confirmation",
    "Guard",
    "Outcome",
    "Provenance",
    "Source",
    "Tier",
    "ToolCall",
    "Verdict",
    "accepts",
    "spoken_yes",
    "typed_yes",
]
