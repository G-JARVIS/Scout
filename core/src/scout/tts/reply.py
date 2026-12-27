"""The short form of a reply (F4, T1.10).

F4 §4.1: "a reply of at most two sentences", and AC7 says the short form is
read while the full text is shown. Two sentences, not a character count: a
reply cut at 120 characters stops mid-word, and a voice that stops mid-word
sounds broken rather than brief.
"""

from __future__ import annotations

import re
from typing import Final

__all__ = ["MAX_SENTENCES", "sentences_in", "short_form"]

MAX_SENTENCES: Final = 2
"""`F4-spoken-replies.md` §4.1."""

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")

_ABBREVIATIONS: Final = frozenset({"e.g.", "i.e.", "etc.", "mr.", "mrs.", "ms.", "dr.", "vs."})


def sentences_in(text: str) -> list[str]:
    """Split a reply into sentences.

    Not a general sentence splitter: a reply Scout wrote is short, plain prose,
    and the only case worth handling is an abbreviation that ends in a full
    stop, which would otherwise make "Open e.g. Chrome" two sentences.
    """
    pieces = [piece.strip() for piece in _SENTENCE_END.split(text.strip()) if piece.strip()]
    joined: list[str] = []
    for piece in pieces:
        if joined and _ends_in_abbreviation(joined[-1]):
            joined[-1] = f"{joined[-1]} {piece}"
        else:
            joined.append(piece)
    return joined


def _ends_in_abbreviation(sentence: str) -> bool:
    words = sentence.split()
    return bool(words) and words[-1].casefold() in _ABBREVIATIONS


def short_form(text: str, most: int = MAX_SENTENCES) -> str:
    """At most two sentences of a reply, or as many as asked for, whole ones.

    A reply with no sentence end at all is returned as it is: adding a full
    stop would be putting words in Scout's mouth, and the voice handles a
    fragment fine.
    """
    sentences = sentences_in(text)
    if len(sentences) <= most:
        return text.strip()
    return " ".join(sentences[:most])
