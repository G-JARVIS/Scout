"""Cancellation (T1.32).

`03-command-pipeline.md` §5, in full: "The user can cancel at any point with
**Esc** or by saying **'stop'**." One sentence, and the hard part is "at any
point" — a turn may be recording, transcribing, waiting on a model, running a
tool, or speaking, and each of those stops differently.

So cancellation is one object passed along a turn rather than a flag each stage
owns. A stage that can be interrupted registers what to do; a stage that cannot
checks `cancelled` between steps. What makes this worth a module of its own is
the guarantee that is easy to lose: **a cancelled turn performs no further
action**. Stopping the audio is cosmetic by comparison. The tool that was about
to run is the one the user is trying to prevent.

What "stop" is not: a command. It never reaches the router or the brain, which
is deliberate — a word that has to be understood before it can stop something
is a word that fails when understanding is what has gone wrong.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final

from scout.log import get_logger

__all__ = ["STOP_WORDS", "Cancellation", "CancelledBy", "is_stop_word"]

log = get_logger(__name__)


class CancelledBy(StrEnum):
    """What stopped the turn, for the record and for the orb."""

    ESCAPE = "escape"
    SPOKEN = "spoken"
    """The user said "stop" (or its Hinglish equivalents)."""

    SHELL = "shell"
    """A `cancel` frame, which covers the orb's own stop control."""

    NEW_TRIGGER = "new_trigger"
    """A fresh capture opened while one was running: barge-in (F4 §4.3)."""


STOP_WORDS: Final = frozenset(
    {
        "stop",
        "stop it",
        "cancel",
        "cancel that",
        "never mind",
        "nevermind",
        "forget it",
        # Hinglish, from F9 §11's evaluation commands. "rehne do" is the one
        # people actually say.
        "ruko",
        "ruk ja",
        "rehne do",
        "rahne do",
        "band karo",
        "chhodo",
        "chodo",
    }
)
"""What counts as stopping, whole.

Whole utterances only: "stop" inside "stop the music" is a command about music,
and treating it as a cancellation would make a plugin impossible to use by
voice. The same rule the Guard uses for a spoken yes.
"""


def is_stop_word(text: str) -> bool:
    """Whether what was said is a stop, and nothing else."""
    cleaned = text.strip().casefold().rstrip(".!?")
    return cleaned in STOP_WORDS


@dataclass(slots=True)
class Cancellation:
    """One turn's cancellation, shared by every stage that can be stopped.

    Args:
        on_cancel: Called once when the turn is cancelled. Each stage that can
            be interrupted adds one — stopping a capture, stopping playback,
            cancelling the task waiting on a model.
    """

    _event: asyncio.Event = field(default_factory=asyncio.Event, init=False)
    _stoppers: list[Callable[[], None]] = field(default_factory=list, init=False)
    _by: CancelledBy | None = field(default=None, init=False)

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    @property
    def by(self) -> CancelledBy | None:
        return self._by

    def on_cancel(self, stop: Callable[[], None]) -> None:
        """Register something to stop.

        Registering after the turn is already cancelled runs it immediately: a
        stage that started while the cancellation was in flight would otherwise
        keep going, which is the race this method exists to lose safely.
        """
        if self.cancelled:
            stop()
            return
        self._stoppers.append(stop)

    def cancel(self, by: CancelledBy = CancelledBy.SHELL) -> None:
        """Stop the turn. Safe to call more than once."""
        if self.cancelled:
            return
        self._by = by
        self._event.set()
        for stop in self._stoppers:
            try:
                stop()
            except Exception:  # noqa: BLE001 - one stage failing must not leave the rest running
                log.warning("cancel.stopper_failed")
        log.info("turn.cancelled", by=str(by))

    async def wait(self) -> CancelledBy:
        """Wait until the turn is cancelled."""
        await self._event.wait()
        return self._by or CancelledBy.SHELL

    def guard(self) -> None:
        """Stop here if the turn was cancelled.

        Raises:
            asyncio.CancelledError: The turn is cancelled. Raised rather than
                returned so that a caller cannot carry on by ignoring a bool —
                which is exactly what a stage about to run a tool must not do.
        """
        if self.cancelled:
            raise asyncio.CancelledError
