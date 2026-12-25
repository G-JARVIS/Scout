"""Matching a transcript against one phrase, and scoring the result (T1.12).

`03-command-pipeline.md` §1 sends a match at **confidence ≥ 0.85** straight to
the tool with no AI call, and its own open questions admit that "the spec does
not define how router confidence is computed or normalised". So this module is
where that number is decided, and the definition is the part worth reviewing:

**Confidence is the similarity of the words the phrase fixed, reduced by the
words nobody accounted for.** A phrase is a sequence of literal tokens and
slots. The literals are what the author promised the user would say; the slots
are what the user fills in. So:

- every literal token is aligned to a token of the transcript, and scored by
  how close the two are (`rapidfuzz`, so "volyum" still matches "volume");
- a literal the transcript does not have at all costs the whole match;
- tokens the transcript has but the phrase never claimed are a penalty,
  because "open chrome and delete my files" is not the command "open chrome".

That last rule is the one that matters for safety. Without it, a short phrase
matches the beginning of any long sentence at full confidence, and the rule
route becomes a way to run a tool by burying its name in a longer request.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final

from rapidfuzz import fuzz

from scout.router.rules import Rule, tokenise
from scout.sdk.schema import MAX_WORDS

__all__ = [
    "LITERAL_FLOOR",
    "Match",
    "match_rule",
]

LITERAL_FLOOR: Final = 0.75
"""How close a transcript token must be to a literal to count as that word.

Below this they are different words rather than a mishearing: "volyum" and
"volume" score 0.92, "value" and "volume" score 0.55. A floor is needed because
a mean over tokens would otherwise let one completely wrong word hide behind
several right ones.
"""

EXTRA_TOKEN_PENALTY: Final = 0.12
"""What each unaccounted-for word costs.

Three extra words take a perfect match below the 0.85 floor and send the
command to the brain, which is the right place for a sentence nobody wrote a
phrase for.
"""

_MAX_SLOT_TOKENS: Final = 4
"""How many words a slot takes when the tool did not say otherwise.

A slot is a **name**: "chrome", "visual studio code", "focus mode". It was 12,
which is a paragraph, and 12 is how "open the site where I practise coding
problems" matched "open {name}" at confidence 1.0 in a live test -- the slot
simply ate the sentence, so nothing was left over for the extra-word penalty to
notice and the brain never saw a request only the brain could answer (T2.35).

A parameter that really is a phrase says so with `maxWords`: a search query or
a song title is not a name, and `web.search` would be useless at four words.
"""

_MAX_PHRASE_TOKENS: Final = MAX_WORDS
"""The most a parameter may raise its own limit to.

The old default, kept as a ceiling: past a dozen words a phrase is a sentence,
and a sentence belongs to the brain whatever it was going to be used for. The
number lives in the schema, which is what refuses a manifest that asks for more.
"""

_POINTING_WORDS: Final = frozenset(
    {
        # Relative pronouns: the user is describing the thing ...
        "where",
        "which",
        "that",
        "who",
        "whom",
        "whose",
        "when",
        "why",
        # ... and the Hinglish ones, the "wala" family included, which is how
        # Hindi points at a thing by describing it.
        "jo",
        "jis",
        "jahan",
        "jaha",
        "jab",
        "wala",
        "wali",
        "wale",
        # Demonstratives: the user is pointing at something already in the
        # conversation or on the screen. "Open it" is a real request and an
        # ambiguous one -- the golden set has it twice, in both languages, and
        # both rows say the turn must ask which.
        "it",
        "this",
        "these",
        "those",
        "them",
        "wo",
        "woh",
        "ye",
        "yeh",
        "isko",
        "usko",
    }
)
"""Words that point at a thing instead of naming it.

"The site where I practise coding problems", "woh site jahan main coding
practice karta hoon" and "open it" are all the same shape of request: the user
described or pointed, and what they meant depends on their life or on what is
in front of them. No application is called "it" and no mode is called "jahan",
so a slot that was supposed to hold a name and holds one of these did not hold
a name -- and a confident wrong answer is worse than the brain's question.

Only slots on the default limit are checked. A parameter that declared
`maxWords` has said it holds a phrase, and a phrase may contain anything:
"play where is my mind on youtube" is a song, and "search for it" is a search.
"""

_MAX_NUMBER_TOKENS: Final = 2
"""A number people say is "thirty" or "forty five", never longer.

Without this, "set volume to whatever you think is reasonable" fills `percent`
with nine words, and the only thing that notices is the schema check.
"""


@dataclass(frozen=True, slots=True)
class Match:
    """What one phrase made of one transcript."""

    rule: Rule
    confidence: float
    arguments: dict[str, Any]
    extra_tokens: int = 0

    @property
    def intent(self) -> str:
        return self.rule.intent


def match_rule(rule: Rule, text: str) -> Match | None:
    """Match `text` against one rule, or None if its literals are not there.

    The alignment is left to right and greedy: literal tokens have to appear in
    the order the phrase wrote them, and a slot takes the words up to the next
    literal. That is what a phrase means — "play {query} on youtube" is not the
    same instruction as "on youtube play {query}" — and it is what keeps this
    cheap enough for the 20 ms budget.
    """
    spoken = tokenise(text)
    if not spoken:
        return None

    captured: dict[str, list[str]] = {}
    scores: list[float] = []
    position = 0
    leading_extra = 0

    for index, token in enumerate(rule.tokens):
        if token.startswith("{"):
            name = token[1:-1]
            following = _next_literal(rule, index)
            if following is None:
                # The slot runs to the end of the sentence.
                captured[name] = spoken[position:]
                position = len(spoken)
                continue
            found = _find(spoken, following, position + 1)
            if found is None:
                return None
            captured[name] = spoken[position:found]
            position = found
            continue

        found = _find(spoken, token, position)
        if found is None:
            return None
        if not scores:
            # Words before the first literal are not part of any slot, so they
            # are extra: "please open chrome" has one.
            leading_extra = found - position
        elif found > position:
            # A gap between two literals that no slot claimed.
            leading_extra += found - position
        scores.append(_similarity(spoken[found], token))
        position = found + 1

    overflow = _overflow(rule, captured)
    if overflow is None:
        return None
    if any(not words for name, words in captured.items() if _is_required(rule, name)):
        return None

    trailing_extra = len(spoken) - position
    extra = leading_extra + trailing_extra + overflow
    literal_score = sum(scores) / len(scores)
    confidence = max(0.0, literal_score - extra * EXTRA_TOKEN_PENALTY)

    return Match(
        rule=rule,
        confidence=round(confidence, 4),
        arguments={name: " ".join(words) for name, words in captured.items()},
        extra_tokens=extra,
    )


def _overflow(rule: Rule, captured: dict[str, list[str]]) -> int | None:
    """How many captured words nobody accounted for, or None for no match.

    Two different answers to a slot that holds more than it should (T2.35):

    - A **name** slot that holds too many words is charged for them. A longer
      name is still a name, so the words past the limit cost what any other
      unaccounted-for word costs and the match falls below the floor by itself
      rather than vanishing -- which keeps the near miss visible in
      `runner_up`, and that is how a missing phrase gets noticed at all.
    - A **number** slot is not: five words is not a number, whatever else it
      is, so there is nothing here to score.

    And a name slot holding a word that points instead of naming is not that
    command in the first place.
    """
    overflow = 0
    for name, words in captured.items():
        over = len(words) - _slot_limit(rule, name)
        if over > 0:
            if _holds_a_number(rule, name):
                return None
            overflow += over
        if _names_a_thing(rule, name) and any(word in _POINTING_WORDS for word in words):
            return None
    return overflow


def _slot_limit(rule: Rule, name: str) -> int:
    """How many words this slot may take, from what the tool declared."""
    declared = rule.params.get(name)
    if not isinstance(declared, dict):
        return _MAX_SLOT_TOKENS
    if declared.get("type") in {"integer", "number"}:
        return _MAX_NUMBER_TOKENS
    asked = declared.get("maxWords")
    if isinstance(asked, int) and not isinstance(asked, bool) and asked > 0:
        return min(asked, _MAX_PHRASE_TOKENS)
    return _MAX_SLOT_TOKENS


def _holds_a_number(rule: Rule, name: str) -> bool:
    declared = rule.params.get(name)
    if not isinstance(declared, dict):
        return False
    return declared.get("type") in {"integer", "number"}


def _names_a_thing(rule: Rule, name: str) -> bool:
    """Whether this slot is supposed to hold a name rather than a phrase."""
    declared = rule.params.get(name)
    if not isinstance(declared, dict):
        return True
    if declared.get("type") in {"integer", "number"}:
        return False
    return not declared.get("maxWords")


def _similarity(spoken: str, literal: str) -> float:
    if spoken == literal:
        return 1.0
    return fuzz.ratio(spoken, literal) / 100


def _find(spoken: list[str], literal: str, start: int) -> int | None:
    """The first token at or after `start` that is this literal word."""
    for index in range(start, len(spoken)):
        if _similarity(spoken[index], literal) >= LITERAL_FLOOR:
            return index
    return None


def _next_literal(rule: Rule, after: int) -> str | None:
    for token in rule.tokens[after + 1 :]:
        if not token.startswith("{"):
            return token
    return None


def _is_required(rule: Rule, name: str) -> bool:
    """Whether a slot must be filled.

    Every slot is required unless the manifest marked the parameter optional:
    a phrase that captured nothing for `{query}` matched the words around a
    query that was never spoken, which is not the command the user gave.
    """
    declared = rule.params.get(name)
    if isinstance(declared, dict):
        return not declared.get("optional", False)
    return True
