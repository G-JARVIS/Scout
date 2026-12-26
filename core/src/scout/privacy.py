"""Masking the patterns that should not leave the laptop (T2.4).

The design spec's mitigation for LLM02: "optional masking of phone numbers,
emails, Aadhaar and PAN patterns", and since T2.69 card numbers, keys and
passwords that are labelled as one. This module does not decide whether to
mask, only how.

**What this is not.** It is not anonymisation and it is not a guarantee. A
screenshot of a bank statement is still a bank statement with the account
number starred out, and text can carry an identifier in a shape no pattern
here knows. The preview exists because of that: masking reduces the common
accident, and the user reading what will be sent is what catches the rest
(F12 §4.2).

Each pattern keeps enough of the value for the user to recognise what was
masked -- the last four digits of a phone number, the domain of an email --
because a preview that reads `[masked] [masked] [masked]` tells them nothing
about whether to allow it.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Final

__all__ = ["KEY_SHAPES", "PATTERNS", "Masked", "card_numbers", "mask"]

KEY_SHAPES: Final = tuple(
    re.compile(pattern)
    for pattern in (
        # Provider key prefixes, stable enough to match on.
        r"\b(?:sk|pk|rk)[-_][A-Za-z0-9_-]{16,}",
        r"\bgsk_[A-Za-z0-9_-]{16,}",
        r"\b(?:gh[pousr]|github_pat)_[A-Za-z0-9_]{20,}",
        r"\bAIza[A-Za-z0-9_-]{20,}",
        r"\bxox[baprs]-[A-Za-z0-9-]{10,}",
        r"\bAKIA[0-9A-Z]{16}\b",
        # A JWT: three dot-separated base64 runs.
        r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}",
        # A PEM block, however it was pasted, to its end or to where it was cut.
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----"
        r"(?s:.*?)(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)",
    )
)
"""Things that are a key whatever the words around them say."""

# A card: thirteen to nineteen digits, spaced or hyphenated as on the card. The
# length alone would take order numbers with it, so the check digit decides.
_CARD: Final = re.compile(r"(?<![\d+])\d(?:[ -]?\d){12,18}(?!\d)")

# "password: hunter2", as a settings file or a welcome mail writes it. Only with
# a `:` or `=`: a page of prose about passwords is not a page of passwords.
_LABELLED: Final = re.compile(
    r"\b(password|passwd|passcode|passphrase|pin|otp|cvv|secret|api[ _-]?key|token)"
    r"(\s*[:=]\s*)(?!\[key\])\S+",
    re.IGNORECASE,
)

_EMAIL: Final = re.compile(r"\b[\w.%+-]+@([\w-]+\.[\w.-]+)\b")

# An Indian mobile number, as it is actually written: ten digits starting 6-9,
# optionally +91 or 0 in front, optionally spaced or hyphenated once.
_PHONE: Final = re.compile(r"(?<![\d-])(?:\+?91[\s-]?|0)?([6-9]\d{4})[\s-]?(\d{5})(?![\d-])")

# Aadhaar: twelve digits, usually in groups of four, never starting 0 or 1.
# The `+` in the lookbehind is what keeps "+919876543210" a phone number: that
# is also twelve digits beginning with a 9, and the country code is the only
# thing that tells them apart.
_AADHAAR: Final = re.compile(r"(?<![\d+])([2-9]\d{3})[\s-]?(\d{4})[\s-]?(\d{4})(?!\d)")

# PAN: five letters, four digits, one letter.
_PAN: Final = re.compile(r"\b([A-Z]{5})(\d{4})([A-Z])\b")

PATTERNS: Final = ("key", "password", "card", "aadhaar", "pan", "phone", "email")
"""What `mask` looks for, in the order it is applied.

Keys first, because one can hold a run of digits that reads as something else,
and cards before Aadhaar for the reason Aadhaar is before phone.
Aadhaar before phone: twelve digits contain a ten-digit run, and the longer
pattern has to win or an Aadhaar number is reported as a phone number with two
digits left over.
"""


@dataclass(frozen=True, slots=True)
class Masked:
    """Text with the patterns replaced, and a count of what was replaced."""

    text: str
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def found(self) -> int:
        return sum(self.counts.values())

    @property
    def summary(self) -> str:
        """One line for the preview: "2 phone numbers, 1 email"."""
        if not self.counts:
            return "nothing matched"
        return ", ".join(
            f"{count} {name}" if count == 1 else f"{count} {name}s"
            for name, count in sorted(self.counts.items())
        )


def card_numbers(text: str) -> list[str]:
    """The runs of digits in `text` that pass a card's check digit."""
    return [match.group() for match in _CARD.finditer(text) if _is_card(match.group())]


def _is_card(written: str) -> bool:
    """Luhn's check: every second digit from the right doubled, the sum a ten."""
    digits = [int(character) for character in written if character.isdigit()]
    doubled = (sum(divmod(digit * 2, 10)) for digit in digits[-2::-2])
    return any(digits) and (sum(digits[::-2]) + sum(doubled)) % 10 == 0


def mask(text: str) -> Masked:
    """Replace every pattern in `PATTERNS`, keeping enough to recognise it.

    Returns the text unchanged, with no counts, when nothing matches -- so a
    caller can tell "masking found nothing" from "masking was not asked for".
    """
    found: Counter[str] = Counter()

    def _count(name: str, replacement: str) -> str:
        found[name] += 1
        return replacement

    def _card(match: re.Match[str]) -> str:
        written = match.group()
        if not _is_card(written):
            return written
        return _count("card number", f"[card ...{re.sub(r'[ -]', '', written)[-4:]}]")

    for shape in KEY_SHAPES:
        text = shape.sub(lambda _: _count("key", "[key]"), text)
    text = _LABELLED.sub(lambda m: _count("password", f"{m.group(1)}{m.group(2)}[hidden]"), text)
    text = _CARD.sub(_card, text)
    text = _AADHAAR.sub(lambda m: _count("aadhaar number", f"[aadhaar ...{m.group(3)}]"), text)
    text = _PAN.sub(lambda m: _count("PAN", f"[PAN {m.group(1)[:3]}...{m.group(3)}]"), text)
    text = _PHONE.sub(lambda m: _count("phone number", f"[phone ...{m.group(2)[-4:]}]"), text)
    text = _EMAIL.sub(lambda m: _count("email address", f"[email @{m.group(1)}]"), text)
    return Masked(text=text, counts=dict(found))
