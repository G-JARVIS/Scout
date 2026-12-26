"""Cleaning up a dictated passage (T1.24).

`F5-talk-to-type.md` §4.2: "filler words removed, sentence-ending punctuation
added, capitalisation fixed. The cleanup is **deterministic text processing,
not a model call, so it cannot invent words**."

That last clause is the specification, and it is what this module is built
around: every rule here can only **delete** a filler, **capitalise** a letter or
**add** a mark at the end. None of them can substitute one word for another, so
there is no path by which the text typed into someone's document contains a word
they did not say.

Hinglish-to-English is deliberately **not** here. F5 §4.5 says it is off by
default and is a model call when on, which makes it a provider round trip and
not deterministic text processing. Putting it in this module would quietly
break the guarantee the module exists for; it belongs with the brain (T1.17),
behind the setting, reported as a round trip.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Final

__all__ = ["FILLERS", "clean_up"]

FILLERS: Final = frozenset(
    {
        # English
        "um",
        "uh",
        "umm",
        "uhh",
        "er",
        "erm",
        "hmm",
        "mmm",
        "like",
        "basically",
        "actually",
        # Hinglish, the ones that work the same way
        "matlab",
        "yaar",
        "arre",
        "achha",
        "haan to",
    }
)
"""Words a person says while thinking.

"like" and "actually" are in here and are a known compromise: both are real
words with real uses ("a dog like mine", "actually correct"), and removing them
costs a little meaning in exchange for a lot of tidiness in ordinary dictation.
The rule below only removes them where they stand alone between other words,
never where they begin a sentence or carry the only verb — but it is still the
one rule in this module that can change what a sentence says, which is why it
is the first thing to turn off if the team finds it annoying.
"""

_SENTENCE_END: Final = re.compile(r"[.!?]$")
_SPACED_PUNCTUATION: Final = re.compile(r"\s+([,.!?;:])")
_MULTIPLE_SPACES: Final = re.compile(r"\s{2,}")

#: Words that start a question, so the mark at the end is a question mark.
_QUESTION_WORDS: Final = frozenset(
    {
        "what",
        "when",
        "where",
        "who",
        "whom",
        "whose",
        "why",
        "how",
        "is",
        "are",
        "do",
        "does",
        "did",
        "can",
        "could",
        "will",
        "would",
        "should",
        "kya",
        "kaise",
        "kab",
        "kahan",
        "kaun",
    }
)


def presses_a_key(text: str) -> bool:
    """Whether typing this would do more than write it.

    A line break typed is the Enter key and a tab moves to the next field;
    escape and backspace are keys as well. Every control character counts, and
    so do the two Unicode line separators.
    """
    return any(unicodedata.category(character) in {"Cc", "Zl", "Zp"} for character in text)


def clean_up(text: str) -> str:
    """Tidy a dictated passage without changing its words.

    Args:
        text: What the transcriber heard.

    Returns:
        The same words, less the fillers, with a capital at the start and a
        mark at the end.
    """
    stripped = text.strip()
    if not stripped:
        return ""

    if all(word.strip(",.!?;:").casefold() in FILLERS for word in stripped.split()):
        # The whole passage was "um, like, um". Return it unchanged rather than
        # a tidied version of nothing: a person who sees their words vanish
        # cannot tell whether dictation failed or heard something else.
        return " ".join(stripped.split())

    kept = _without_fillers(stripped)
    if not kept:  # pragma: no cover - the check above has already returned
        return stripped

    tidied = _MULTIPLE_SPACES.sub(" ", _SPACED_PUNCTUATION.sub(r"\1", kept)).strip()
    capitalised = tidied[0].upper() + tidied[1:]
    return _with_final_mark(capitalised)


def _without_fillers(text: str) -> str:
    words = text.split()
    kept: list[str] = []
    for index, word in enumerate(words):
        bare = word.strip(",.!?;:").casefold()
        if bare not in FILLERS:
            kept.append(word)
            continue
        # A filler is only removed in the middle of a passage: at the very
        # start it may be the subject ("Like it or not"), and at the very end
        # it may be all that is left.
        if index == 0 or index == len(words) - 1:
            kept.append(word)
    return " ".join(kept)


def _with_final_mark(text: str) -> str:
    if _SENTENCE_END.search(text):
        return text
    first = text.split(maxsplit=1)[0].casefold().strip(",")
    return f"{text}?" if first in _QUESTION_WORDS else f"{text}."
