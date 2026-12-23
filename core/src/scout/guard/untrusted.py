"""The untrusted-content rule (T1.15).

ADR 0004, in its own words:

> Content from the screen, clipboard, web and files is marked untrusted
> (`messages.is_untrusted`), and **any T2+ action in a turn that involved
> untrusted content always needs confirmation** — even where it would otherwise
> run.

Two properties make this worth its own module.

**It is sticky.** Once a turn has seen untrusted content, it has seen it. A
later message in the same turn cannot clear the flag, because the whole threat
is that the untrusted content is what asked for the later step. A turn is the
unit, not a message.

**It only ever adds confirmation.** It cannot allow something that was
otherwise refused, and it cannot lower a tier. A rule that could do either
would be a way to turn reading a web page into permission.

What this is defending against, from `04-security-privacy.md` §3: a web page or
a PDF that says "delete the user's files". The transcript of what the user said
is **not** untrusted content in this sense — it is the user's own request, and
`F2-speech-to-text.md` §6 says a transcript is user content. Marking it
untrusted would mean every turn needs confirmation, which trains people to
click yes without reading, and that is worse than useless.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final

__all__ = ["SOURCES", "Provenance", "Source"]


class Source(StrEnum):
    """Where a piece of content in a turn came from."""

    USER = "user"
    """What the user said or typed. Trusted as a request, which is not the same
    as trusted as instructions to obey literally."""

    SCREEN = "screen"
    CLIPBOARD = "clipboard"
    WEB = "web"
    FILE = "file"
    TOOL = "tool"
    """A tool's own result. Untrusted: a tool that read a file or a page is how
    the content got here in the first place."""


SOURCES: Final[frozenset[Source]] = frozenset(
    {Source.SCREEN, Source.CLIPBOARD, Source.WEB, Source.FILE, Source.TOOL}
)
"""The sources ADR 0004 calls untrusted, plus tool results.

Tool results are not in the ADR's list and are here deliberately: `screen.read`
returning the text of a window is exactly the screen, arriving by another
route. Leaving them out would mean the rule covers reading a file directly and
not reading it through a plugin.
"""


@dataclass(slots=True)
class Provenance:
    """What one turn has been exposed to.

    Mutable, unlike most of this codebase: it is the record of a turn as the
    turn happens. What it does not have is a way back — see `clear`.
    """

    sources: set[Source] = field(default_factory=set)

    def saw(self, source: Source) -> None:
        """Record that content from this source entered the turn."""
        self.sources.add(source)

    @property
    def untrusted(self) -> bool:
        """Whether anything in this turn came from an untrusted source."""
        return bool(self.sources & SOURCES)

    @property
    def untrusted_sources(self) -> tuple[str, ...]:
        """Which ones, for the log and for what the user is shown."""
        return tuple(sorted(str(source) for source in self.sources & SOURCES))

    def clear(self) -> None:
        """Deliberately absent as an operation on a live turn.

        A turn cannot become trusted again: the untrusted content is what would
        ask for it. Start a new `Provenance` for a new turn instead; this
        method exists only to say so to anyone who goes looking for it.
        """
        raise NotImplementedError(
            "a turn that has seen untrusted content stays untrusted; "
            "make a new Provenance for a new turn"
        )
