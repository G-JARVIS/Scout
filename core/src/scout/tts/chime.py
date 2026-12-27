"""One soft sound when the wake word is heard, and one when something is done (T3.33).

`08-design-system.md` §6. They are made here rather than shipped as files: two notes
and a fade are a few lines, and there is no recording whose licence has to be kept.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Final

import numpy as np

from scout.log import get_logger
from scout.tts.playback import Playback, PlaybackError
from scout.tts.voice import Spoken

__all__ = ["DONE", "WAKE", "Chimes", "chime"]

log = get_logger(__name__)

WAKE: Final = "wake"
DONE: Final = "done"

NOTES: Final = {WAKE: (587.33, 880.0), DONE: (880.0, 659.26)}
"""Up when Scout begins to listen, and down when it has finished."""

SECONDS: Final = 0.24
LOUDEST: Final = 0.1


def chime(name: str, *, sample_rate: int = 22_050) -> Spoken:
    """Two notes, the second one coming in as the first fades."""
    time = np.arange(int(SECONDS * sample_rate)) / sample_rate
    made = np.zeros_like(time)
    for note, begins in zip(NOTES[name], (0.0, SECONDS * 0.3), strict=True):
        since = np.clip(time - begins, 0.0, None)
        # In over 8 ms and out slowly, so that neither end is a click.
        swell = np.minimum(since / 0.008, 1.0) * np.exp(-since * 18.0)
        made += np.sin(2 * np.pi * note * since) * swell
    made *= np.minimum((SECONDS - time) / 0.03, 1.0)
    made[-1] = 0.0
    made *= LOUDEST / np.abs(made).max()
    return Spoken(samples=made.astype(np.float32), sample_rate=sample_rate)


class Chimes:
    """Plays them, when they are wanted.

    Args:
        wanted: Whether one is to be heard now: its switch, and the mute.
        playback: One of its own, so that a chime never cuts off a reply.
    """

    def __init__(self, wanted: Callable[[str], bool], playback: Playback | None = None) -> None:
        self.wanted = wanted
        self._playback = playback or Playback()

    async def play(self, name: str) -> None:
        if not self.wanted(name):
            return
        try:
            await self._playback.play(chime(name))
        except PlaybackError as error:
            log.info("chime.no_device", problem=error)
