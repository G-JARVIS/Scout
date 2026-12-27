"""Playing a reply, and stopping it (T1.10, T1.32).

F4 §4.3 is the interesting requirement: "A new trigger while speech is playing
stops playback immediately — barge-in. So does `cancel` and so does mute."
Immediately means the current buffer, not the current sentence: a user who has
started talking is not waiting for Scout to finish its thought.

Playback goes through `sounddevice`, in small blocks, with a cancel checked
between them. A whole reply handed to the sound card at once cannot be stopped
without closing the device, and closing a device mid-reply is a click in the
speakers every time anyone interrupts.
"""

from __future__ import annotations

import asyncio
from typing import Final

from scout.audio.level import loudness
from scout.log import get_logger
from scout.tts.voice import Spoken

__all__ = ["BLOCK_FRAMES", "Playback", "PlaybackError"]

log = get_logger(__name__)

BLOCK_FRAMES: Final = 1024
"""About 46 ms at 22.05 kHz: short enough that a barge-in is not heard as a
delay, long enough not to starve the device."""


class PlaybackError(RuntimeError):
    """The sound device could not be used."""


class Playback:
    """One speaker at a time.

    A second reply while one is playing replaces it rather than queueing behind
    it: a queue of spoken replies is a Scout that talks over the next thing the
    user says, and F4 §4.4 already says a muted reply is not kept for later.
    """

    def __init__(self) -> None:
        self._cancelled = asyncio.Event()
        self._playing = False
        self._level = 0.0

    @property
    def level(self) -> float:
        """How loud what is playing now is, for the orb. Nothing between replies."""
        return self._level

    @property
    def playing(self) -> bool:
        return self._playing

    def stop(self) -> None:
        """Stop whatever is playing. Safe to call when nothing is."""
        if self._playing:
            log.info("tts.stopped")
        self._cancelled.set()

    async def play(self, spoken: Spoken) -> bool:
        """Play a reply. Returns whether it finished rather than being stopped."""
        import sounddevice  # noqa: PLC0415 - initialises an audio device on import

        self._cancelled.clear()
        self._playing = True
        finished = False
        try:
            stream = sounddevice.OutputStream(
                samplerate=spoken.sample_rate, channels=1, dtype="float32"
            )
        except Exception as error:
            self._playing = False
            raise PlaybackError(f"no usable sound device: {error}") from error

        try:
            await asyncio.to_thread(stream.start)
            for start in range(0, len(spoken.samples), BLOCK_FRAMES):
                if self._cancelled.is_set():
                    break
                block = spoken.samples[start : start + BLOCK_FRAMES]
                self._level = loudness(block)
                await asyncio.to_thread(stream.write, block.reshape(-1, 1))
            else:
                finished = True
        finally:
            self._playing = False
            self._level = 0.0
            await asyncio.to_thread(stream.stop)
            await asyncio.to_thread(stream.close)
        return finished
