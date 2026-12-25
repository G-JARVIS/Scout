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

__all__ = ["LooksLikeASecretError", "looks_like_a_secret"]


class LooksLikeASecretError(ValueError):
    """The content reads as a credential, so it is not saved."""


NAMED: Final = re.compile(
    r"\b(?:api[\s_-]?key|secret|password|passwd|pass(?:code|phrase)?|pin|otp|token|"
    r"credential|private[\s_-]?key|ssh[\s_-]?key|licen[sc]e[\s_-]?key)\b"
    r"\s*(?:is|=|:|hai)\s*\S+",
    re.IGNORECASE,
)
"""A word for a credential, with a value after it.

"my password is hunter2", "api_key = sk-...", "mera pin hai 4321". The copula
is required: "what is my password" and "I changed my password" name no value
and are not refused."""

SHAPED: Final = tuple(
    re.compile(pattern)
    for pattern in (
        # Provider key prefixes, stable enough to match on.
        r"\b(?:sk|pk|rk)-[A-Za-z0-9_-]{16,}",
        r"\bgh[pousr]_[A-Za-z0-9]{20,}",
        r"\bAIza[A-Za-z0-9_-]{20,}",
        r"\bxox[baprs]-[A-Za-z0-9-]{10,}",
        r"\bAKIA[0-9A-Z]{16}\b",
        # A JWT: three dot-separated base64 runs.
        r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}",
        # A PEM block, however it was pasted.
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
        # Sixteen digits in four groups: a card number, spoken or typed.
        r"\b(?:\d[ -]?){15}\d\b",
    )
)
"""Things that are a credential whatever the sentence around them says."""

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
    if NAMED.search(content):
        return "that reads like a password or a key, and I will not keep one"
    for pattern in SHAPED:
        if pattern.search(content):
            return "that reads like a key, a token or a card number, and I will not keep one"
    if RANDOM_RUN.search(content):
        return (
            "that has a long random-looking string in it, which I will not keep in case it is a key"
        )
    return None
