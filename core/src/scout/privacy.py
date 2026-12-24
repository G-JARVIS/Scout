"""Masking the patterns that should not leave the laptop (T2.4).

The design spec's mitigation for LLM02: "optional masking of phone numbers,
emails, Aadhaar and PAN patterns". This module is that, and nothing else -- it
does not decide whether to mask, only how.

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

__all__ = ["PATTERNS", "Masked", "mask"]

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

PATTERNS: Final = ("aadhaar", "pan", "phone", "email")
"""What `mask` looks for, in the order it is applied.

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


def mask(text: str) -> Masked:
    """Replace every pattern in `PATTERNS`, keeping enough to recognise it.

    Returns the text unchanged, with no counts, when nothing matches -- so a
    caller can tell "masking found nothing" from "masking was not asked for".
    """
    found: Counter[str] = Counter()

    def _count(name: str, replacement: str) -> str:
        found[name] += 1
        return replacement

    text = _AADHAAR.sub(lambda m: _count("aadhaar number", f"[aadhaar ...{m.group(3)}]"), text)
    text = _PAN.sub(lambda m: _count("PAN", f"[PAN {m.group(1)[:3]}...{m.group(3)}]"), text)
    text = _PHONE.sub(lambda m: _count("phone number", f"[phone ...{m.group(2)[-4:]}]"), text)
    text = _EMAIL.sub(lambda m: _count("email address", f"[email @{m.group(1)}]"), text)
    return Masked(text=text, counts=dict(found))
