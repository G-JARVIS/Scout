"""What is worth offering to remember, and how often (F15 §4.8, T3.30).

Said in passing: "I use VS Code, how do I change the font?". The first half is true
tomorrow as well, and the user will have to say it again unless somebody asks.

Rules, and not the model. The model would have to be asked after every turn, and
one that has just read a page would be offering the page's ideas; these look only at
the user's own words. They are narrow on purpose: a question missed costs nothing,
and a question too many is one the user stops reading.

Nothing here saves anything. It returns a line, and the user is asked about it.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final

from scout.memory.keeper import Kind

__all__ = ["REST", "Noticed", "Noticer", "worth_remembering"]

REST: Final = timedelta(hours=1)
"""The least time between two offers, whatever became of the first."""

LONGEST_REQUEST: Final = 40
FEWEST_WORDS: Final = 3
MOST_WORDS: Final = 15


@dataclass(frozen=True, slots=True)
class Noticed:
    """A line in the user's own words, and what kind of memory it would be."""

    content: str
    kind: Kind


ABOUT_ME: Final = (
    r"name|editor|browser|laptop|phone|college|university|school|course|branch|degree|"
    r"job|company|office|city|language|birthday"
)
"""What "my ... is" may be about. A list, so that Scout does not offer to keep what
people say in passing about their health, their family or their money."""

_LASTING: Final[tuple[tuple[str, Kind], ...]] = (
    (r"i (?:always |usually |mostly )?(?:use|prefer|like)\b .+", "preference"),
    (r"i (?:always|usually) .+", "preference"),
    (r"i (?:study|work|live|speak) .+", "fact"),
    (rf"my (?:{ABOUT_ME}) is .+", "fact"),
    (r"call me \S+", "preference"),
    # Hinglish, in the spellings speech-to-text returns.
    (r"(?:mujhe|mereko) .+ pasand (?:hai|nahi|nahin)(?: hai)?", "preference"),
    (r"(?:main|mai|mein) .+ use kart[aei] (?:hoon|hun|hu)", "preference"),
    (r"(?:main|mai|mein) .+ (?:rehta|rehti|padhta|padhti) (?:hoon|hun|hu)", "fact"),
    (rf"mer[aei] (?:naam|{ABOUT_ME}) .+ hai", "fact"),
)

LASTING: Final = tuple((re.compile(each, re.IGNORECASE), kind) for each, kind in _LASTING)

QUESTION: Final = re.compile(
    r"\b(?:what|which|who|whose|how|why|when|where|kya|kaun|kaunsa|kaise|kab|kahan|kitna)\b",
    re.IGNORECASE,
)

PASSING: Final = re.compile(
    r"\b(?:today|tonight|tomorrow|yesterday|now|currently|this|that|these|those|it|"
    r"here|there|you|aaj|kal|abhi|ye|yeh|wo|woh|isko|usko|yahan|wahan)\b",
    re.IGNORECASE,
)
"""True today, or about something only this conversation can point at."""

FOR_SOMEBODY: Final = re.compile(
    r"\b(?:write|draft|reply|send|tell|say|type|message|email|mail|translate|rewrite|"
    r"summari[sz]e|proofread|likho|likh|bhejo|bolo)\b|[:\"\u201c\u201d\n]",
    re.IGNORECASE,
)
"""The words after these are a message, or somebody else's, and not about the user."""

NUMBER: Final = re.compile(r"(?:\d[ -]?){6,}")
"""A phone number, an account, an id: never something to ask about."""

_PARTS = re.compile(r"([^,.;?!]+)([,.;?!]*)")
_JOINTS = re.compile(r"\s(?:so|but|because|since|isliye|toh|lekin|kyunki)\s", re.IGNORECASE)
_OPENING = re.compile(
    r"^(?:by the way|btw|actually|also|and|ok|okay|hey scout|scout|waise)\s+", re.IGNORECASE
)


def worth_remembering(said: str) -> Noticed | None:
    """The first lasting thing the user said about themselves, or None."""
    text = said.strip()
    if len(text.split()) > LONGEST_REQUEST or FOR_SOMEBODY.search(text):
        return None
    for part, ending in _PARTS.findall(text):
        if "?" in ending:
            continue
        for piece in _JOINTS.split(part):
            line = _OPENING.sub("", " ".join(piece.split()))
            kind = _lasting(line)
            if kind is not None:
                return Noticed(content=line, kind=kind)
    return None


def _lasting(line: str) -> Kind | None:
    if not FEWEST_WORDS <= len(line.split()) <= MOST_WORDS:
        return None
    if QUESTION.search(line) or PASSING.search(line) or NUMBER.search(line):
        return None
    return next((kind for pattern, kind in LASTING if pattern.fullmatch(line)), None)


class Noticer:
    """Decides whether this turn ends with an offer.

    What was offered is kept in memory only. The user may have said no, and a list of
    what somebody did not want kept is not something to keep.
    """

    def __init__(self, *, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._clock = clock
        self._last: datetime | None = None
        self._asked: set[str] = set()

    def notice(self, said: str) -> Noticed | None:
        """The line to offer, once. The next one waits for `REST`."""
        if self._last is not None and self._clock() - self._last < REST:
            return None
        found = worth_remembering(said)
        if found is None or found.content.casefold() in self._asked:
            return None
        return found

    def offered(self, line: Noticed) -> None:
        """The user is being asked about this one."""
        self._last = self._clock()
        self._asked.add(line.content.casefold())
