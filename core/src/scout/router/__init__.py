"""The rule route: known commands, matched without an AI call.

`03-command-pipeline.md` stage 5. A transcript is matched against the phrases
plugins declared in their manifests; a match at confidence 0.85 or more calls
the tool directly, and everything else goes to the brain.

The router decides *what* to call. Whether it may run is the Guard's question,
and a routed call is checked exactly like one the brain asked for (stage 7).
"""

from __future__ import annotations

from scout.router.match import LITERAL_FLOOR, Match, match_rule
from scout.router.numbers import number_in, words_to_number
from scout.router.router import CONFIDENCE_FLOOR, Decision, RuleRouter
from scout.router.rules import Rule, RuleError, Slot, rules_from_manifest, tokenise

__all__ = [
    "CONFIDENCE_FLOOR",
    "LITERAL_FLOOR",
    "Decision",
    "Match",
    "Rule",
    "RuleError",
    "RuleRouter",
    "Slot",
    "match_rule",
    "number_in",
    "rules_from_manifest",
    "tokenise",
    "words_to_number",
]
