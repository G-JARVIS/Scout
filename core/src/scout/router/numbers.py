"""Numbers as people say them (T1.12).

"set volume to thirty" has to reach a tool that takes `percent` 0 to 100, and
"thirty" is not a number. Whisper writes small numbers as words about as often
as digits — which it chooses depends on the sentence — so a router that only
understood digits would route half of the same command and send the other half
to the brain.

Only what a command needs: nothing above a hundred, no decimals, no negatives.
A volume is a percentage and a delay is seconds; neither is 1.5 or a million.
"""

from __future__ import annotations

import re
from typing import Final

__all__ = ["number_in", "words_to_number"]

_DIGITS: Final = re.compile(r"\b(\d{1,3})\b")

_ONES: Final = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
}

_TENS: Final = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fourty": 40,  # a common misspelling, and Whisper writes it
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}

#: Hindi numbers that turn up in Hinglish commands. Only the round ones a
#: volume or a brightness is actually set to: "volume pachas kar do". T1.8's
#: clips are what will say whether the rest are worth adding.
_HINDI: Final = {
    "ek": 1,
    "do": 2,
    "teen": 3,
    "char": 4,
    "paanch": 5,
    "panch": 5,
    "das": 10,
    "bees": 20,
    "tees": 30,
    "chalis": 40,
    "pachas": 50,
    "saath": 60,
    "sattar": 70,
    "assi": 80,
    "nabbe": 90,
    "sau": 100,
}

_WORDS: Final = {**_ONES, **_TENS, **_HINDI, "hundred": 100}


def words_to_number(text: str) -> int | None:
    """Read a number written in words: "thirty", "forty five", "tees".

    Compound tens are added together, which is how English says them: "forty
    five" is 45. Anything else — a word that is not a number, two numbers in a
    row that do not compose — gives None rather than a guess.
    """
    tokens = [token for token in re.findall(r"[a-z]+", text.lower()) if token in _WORDS]
    if not tokens:
        return None

    total: int | None = None
    for token in tokens:
        value = _WORDS[token]
        if total is None:
            total = value
            continue
        # "forty five", but not "thirty forty".
        if total in _TENS.values() and value < 10:  # noqa: PLR2004 - a single digit
            total += value
            continue
        return None
    return total


def number_in(text: str) -> int | None:
    """The number in a phrase, written either way.

    Digits win: if the transcript says "30", that is what the user said. "to
    30" and "thirty" both give 30; "chrome" gives None.
    """
    digits = _DIGITS.search(text)
    if digits is not None:
        return int(digits.group(1))
    return words_to_number(text)
