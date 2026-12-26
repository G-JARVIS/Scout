"""What must never become a memory (F15 §6, T2.19).

A memory is read back into the brain's prompt on later turns, and the prompt
goes to whichever provider the user configured. So a key that gets saved as a
memory is a key that leaves the machine -- quietly, once per turn, for as long
as the memory lives.

The rule is therefore refusal, not masking: Scout says it will not keep that
rather than keeping a redacted version, because a redacted secret is still a
row saying the user has one, and the user would believe the fact was kept.

What this catches is written to be noisy in the right direction. A missed key
ends up in a prompt; a wrongly refused sentence costs the user one rephrase.
"""

from __future__ import annotations

import re
from typing import Final

from scout.privacy import KEY_SHAPES, card_numbers

__all__ = ["LooksLikeASecretError", "looks_like_a_secret"]


class LooksLikeASecretError(ValueError):
    """The content reads as a credential, so it is not saved."""


WORD: Final = (
    r"\b(?:api[\s_-]?key|password|passwd|pass(?:code|phrase)|pin(?!\s*code)|otp|cvv|"
    r"private[\s_-]?key|ssh[\s_-]?key)\b"
)
"""Words that are about a credential and about nothing else.

Not "pin code", which is as often a postal address: `NAMED` has a rule for it.
"""

BETWEEN: Final = r"[^.?!\n]{0,40}?"
"""What may stand between the word and the value: "... for my gmail"."""

NAMED: Final = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        # "my password is hunter2", "api_key = sk-...", "mera pin hai 4321".
        r"\b(?:api[\s_-]?key|secret|password|passwd|pass(?:code|phrase)?|pin|otp|token|"
        r"credential|private[\s_-]?key|ssh[\s_-]?key|licen[sc]e[\s_-]?key)\b"
        r"\s*(?:is|=|:|hai)\s*\S+",
        # "the password for my gmail is hunter2", "wifi password - Tr0ub4dor".
        WORD + BETWEEN + r"(?:\b(?:is|was|hai|tha)\b|=|:|\s[-\u2013\u2014])\s*\S+",
        # "wifi password Tr0ub4dor": the next word has a digit in it.
        WORD + r"\s+\S*\d\S*",
        # "my ATM pin for HDFC, 4321": digits after a word that means digits.
        r"\b(?:pin(?!\s*code)|otp|cvv)\b" + BETWEEN + r"\b\d{3,8}\b",
        # Four digits are a card's PIN. Six are where somebody lives.
        r"\bpin\s*code\b" + BETWEEN + r"\b\d{4}\b",
    )
)
"""A word for a credential, with a value somewhere after it.

A value is required: "what is my password" and "I changed my password" name
none and are not refused."""

SPOKEN_CARD: Final = re.compile(r"\b(?:\d[ -]?){15}\d\b")
"""Sixteen digits, whether or not they pass a card's check: one misheard digit
does not make the other fifteen safe to keep."""

RANDOM_RUN: Final = re.compile(
    r"\b(?=[A-Za-z0-9_+/-]*\d)(?=[A-Za-z0-9_+/-]*[A-Za-z])[A-Za-z0-9_+/-]{24,}\b"
)
"""A long unbroken run of letters and digits: the shape of a key, even an
unfamiliar one. Checked last, because it is the loosest of these rules."""


def looks_like_a_secret(content: str) -> str | None:
    """Why this must not be saved, or None when it may be.

    A sentence rather than a boolean: being told "I will not keep a password"
    is something the user can act on, and "no" is not.
    """
    if any(pattern.search(content) for pattern in NAMED):
        return "that reads like a password or a key, and I will not keep one"
    shaped = any(pattern.search(content) for pattern in KEY_SHAPES)
    if shaped or SPOKEN_CARD.search(content) or card_numbers(content):
        return "that reads like a key, a token or a card number, and I will not keep one"
    if RANDOM_RUN.search(content):
        return (
            "that has a long random-looking string in it, which I will not keep in case it is a key"
        )
    return None
