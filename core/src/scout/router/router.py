"""The rule route: a known command, with no AI call (T1.12).

`03-command-pipeline.md` §1 stage 5: "Known commands are matched by patterns and
aliases. A match at **confidence ≥ 0.85** goes straight to the tool, **no AI
call**." Stage 7 still applies — a routed call goes to the Guard like any
other. The router decides *what* to call, never whether it is allowed.

Under 20 ms for the whole decision (§7), which is the reason the matching is a
left-to-right token alignment rather than anything cleverer.

Three decisions this module makes that the spec left open:

**A near-tie is not a match.** Two rules that both clear 0.85 within a hair of
each other mean the phrases are ambiguous, and picking the first is picking by
load order. Those go to the brain, which can ask.

**Numbers are read, not stored as words.** "set volume to thirty" has to reach
`set_volume` as 30: a tool that takes `percent` 0 to 100 cannot do anything
with "thirty". The words are converted here, where the phrase said which slot
is a number, rather than in every plugin.

**Confidence belongs to the words, not to the speaker.** The transcript's own
confidence (F2) is a different number from this one and is deliberately not
multiplied in: a quiet voice saying an exact command is still an exact command.
What F2 §6 requires — that a low-confidence transcript does not take the rule
route — is the pipeline's call to make with both numbers in hand, and
`route` reports what it saw so that it can.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Final

from scout.ipc.protocol import Route
from scout.log import get_logger
from scout.router.match import Match, match_rule
from scout.router.numbers import number_in
from scout.router.rules import Rule, filled

__all__ = [
    "CONFIDENCE_FLOOR",
    "Decision",
    "RuleRouter",
]

log = get_logger(__name__)

CONFIDENCE_FLOOR: Final = 0.85
"""`03-command-pipeline.md` §1 and `F6-open-and-search.md` §4.1."""

TIE_MARGIN: Final = 0.05
"""How far ahead the best match must be to be treated as the answer.

Two rules within this of each other are two readings of the same sentence, and
the router does not guess between them.
"""


@dataclass(frozen=True, slots=True)
class Decision:
    """What the router concluded, including when it concluded nothing.

    `route` is what the pipeline acts on; the rest is what the log and the
    `commands` row record, so that a command which went to the brain can be
    explained afterwards rather than just being slow.
    """

    route: Route
    intent: str | None = None
    tool: str | None = None
    plugin: str | None = None
    arguments: dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.0
    risk_tier: int = 0
    reason: str = ""
    runner_up: str | None = None

    @property
    def matched(self) -> bool:
        return self.route == "rule"

    def as_log_fields(self) -> dict[str, object]:
        """INFO-safe: what was decided, never what was said."""
        return {
            "route": self.route,
            "intent": self.intent,
            "confidence": round(self.confidence, 3),
            "risk_tier": self.risk_tier,
            "reason": self.reason,
        }


class RuleRouter:
    """Matches a transcript against the phrases plugins declared.

    Args:
        rules: Every phrase from every loaded plugin. The router does not read
            manifests itself: the plugin host owns loading, and this way a
            disabled plugin's phrases simply are not here.
        floor: The confidence a match needs. The spec's 0.85 unless a test
            needs to see what happens around it.
    """

    def __init__(self, rules: list[Rule], *, floor: float = CONFIDENCE_FLOOR) -> None:
        self._rules = rules
        self._floor = floor

    @property
    def rules(self) -> list[Rule]:
        return list(self._rules)

    def replace(self, rules: list[Rule]) -> None:
        """Swap the whole set of phrases.

        Two things produce rules now: a plugin's manifest, which changes when a
        plugin is loaded or disabled, and the `modes` table, which changes when
        the user edits a mode (T2.3). Composing them stays outside -- the
        router is handed rules and never reaches for them -- but it has to be
        possible to hand it a new set without building a new pipeline around it.
        """
        self._rules = list(rules)

    def route(self, text: str) -> Decision:
        """Decide how one transcript should be handled.

        Never raises: a transcript is user content, and anything it does not
        match goes to the brain rather than becoming an error (F2 §6).
        """
        if not text.strip():
            return Decision(route="llm", reason="nothing was said")

        matches = sorted(
            (found for rule in self._rules if (found := match_rule(rule, text)) is not None),
            key=_ranking,
            reverse=True,
        )
        if not matches:
            return Decision(route="llm", reason="no phrase matched")

        best = matches[0]
        if best.confidence < self._floor:
            decision = Decision(
                route="llm",
                confidence=best.confidence,
                reason=f"best match {best.intent} scored under the floor",
                runner_up=best.intent,
            )
            log.info("router.decided", **decision.as_log_fields())
            return decision

        contender = next(
            (other for other in matches[1:] if other.intent != best.intent),
            None,
        )
        if (
            contender is not None
            and best.confidence - contender.confidence < TIE_MARGIN
            and not _is_more_specific(best, contender)
        ):
            decision = Decision(
                route="llm",
                confidence=best.confidence,
                reason=f"{best.intent} and {contender.intent} are too close to choose between",
                runner_up=contender.intent,
            )
            log.info("router.decided", **decision.as_log_fields())
            return decision

        decision = self._accept(best, runner_up=contender.intent if contender else None)
        log.info("router.decided", **decision.as_log_fields())
        return decision

    def _accept(self, match: Match, *, runner_up: str | None) -> Decision:
        return Decision(
            route="rule",
            intent=match.intent,
            tool=match.rule.tool,
            plugin=match.rule.plugin,
            arguments=_typed(match),
            confidence=match.confidence,
            risk_tier=match.rule.risk_tier,
            reason="matched a declared phrase",
            runner_up=runner_up,
        )


def _ranking(match: Match) -> tuple[float, int, int]:
    """How matches are ordered: confidence, then how specific the phrase is.

    "start work mode" matches the mode's own trigger phrase and `open {name}`
    at the same confidence, because the slot swallows "work mode" and leaves no
    word unaccounted for. Scoring cannot separate them -- both describe the
    sentence perfectly -- so what separates them is that one phrase was written
    for exactly these words and the other is a template that happens to fit
    (T2.42). Fewer slots first, then the longer phrase.
    """
    return (match.confidence, -len(match.rule.slots), len(match.rule.tokens))


def _is_more_specific(best: Match, contender: Match) -> bool:
    """Whether the winner is a deliberate wording and the runner-up a template.

    Only this shape: strictly fewer slots. Two phrases with the same number of
    slots at the same confidence are a real tie and go to the brain, which is
    `03-command-pipeline.md` §1's rule and stays untouched.
    """
    return len(best.rule.slots) < len(contender.rule.slots)


def _typed(match: Match) -> dict[str, Any]:
    """Turn captured words into the types the tool declared.

    Only numbers, and only where the manifest says a parameter is one. The
    schema check that follows (T1.16) rejects rather than coerces, which is
    exactly why the coercion that *is* wanted — "thirty" to 30 — has to be
    deliberate and declared rather than guessed at by the receiver.
    """
    typed: dict[str, Any] = {
        name: filled(value, match.arguments) for name, value in match.rule.arguments.items()
    }
    for name, words in match.arguments.items():
        declared = match.rule.params.get(name)
        if name not in match.rule.params:
            # A slot the tool does not declare, captured only to be put inside
            # a fixed argument: "{city} ka weather batao" searches for "pune
            # weather", and `web_search` never hears of a city (T2.42).
            continue
        kind = declared.get("type") if isinstance(declared, dict) else None
        if kind in {"integer", "number"}:
            value = number_in(words)
            if value is None:
                # Leave the words. The schema check will refuse them, which is
                # a clearer failure than a silent zero.
                typed[name] = words
            else:
                typed[name] = value
        else:
            typed[name] = words
    return typed
