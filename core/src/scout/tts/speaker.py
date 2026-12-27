"""What Scout says out loud, and when it does not (T1.10, T1.11).

This is the module that holds F4's rules, so that neither the voice nor the
sound device has to:

- **Muted, nothing is synthesised at all** (§4.4). Not synthesised and
  discarded: a muted machine should not be doing the work, and a reply that was
  synthesised while muted is a reply something could still play by mistake.
- **A muted reply is not kept for later** (§4.4, AC4). Unmuting does not
  replay it.
- **A failed engine is not an error the user sees twice** (§4.5, AC5). The text
  still arrives; the failure is logged once per reply.
- **Only the short form is spoken** (AC7). The full text is what the shell
  shows.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager, nullcontext
from dataclasses import dataclass

from scout.log import get_logger
from scout.tts.playback import Playback, PlaybackError
from scout.tts.reply import MAX_SENTENCES, short_form
from scout.tts.voice import SpeechError, Spoken, Voice

__all__ = ["Reply", "Speaker"]

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Reply:
    """A reply as it leaves the core: what is shown, and whether it was read."""

    text: str
    spoken: bool
    """False when muted, when speech is off, or when the engine failed. The
    shell shows the text either way (`reply.text` carries this field)."""

    spoken_text: str = ""
    """The short form that was actually read, for the record."""


class Speaker:
    """Speaks replies, unless something says not to."""

    def __init__(
        self, voice: Voice, playback: Playback | None = None, *, enabled: bool = True
    ) -> None:
        self._voice = voice
        self._playback = playback or Playback()
        self._enabled = enabled
        self._muted = False
        self._interruptions = 0
        self.sentences = MAX_SENTENCES
        """How much of a reply is read aloud: the user's choice of its length."""
        self.around: Callable[[], AbstractAsyncContextManager[None]] = nullcontext
        """Held while something plays: how the orb comes to be speaking."""

    @property
    def level(self) -> float:
        """How loud Scout's voice is at this moment, from 0 to 1."""
        return self._playback.level

    @property
    def muted(self) -> bool:
        return self._muted

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_muted(self, muted: bool) -> None:
        """Mute or unmute. Muting stops anything already playing (F4 §4.3)."""
        self._muted = muted
        if muted:
            self.interrupt()
        log.info("tts.mute_changed", muted=muted)

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        if not enabled:
            self.interrupt()

    def interrupt(self) -> None:
        """Barge-in: a new trigger, or `cancel`, while Scout is speaking."""
        self._interruptions += 1
        self._playback.stop()

    async def prepare(self, text: str) -> Spoken | None:
        """Make the speech for a reply, or None when it will not be read.

        Apart from `play`, so that the text can be on the screen, marked as spoken or
        not, before the first word is heard. Never raises for a speech problem: a
        reply the user cannot hear is still one they can read (F4 §4.5).
        """
        short = short_form(text, self.sentences)
        if self._muted or not self._enabled or not short.strip():
            # Not synthesised at all, and not kept: unmuting replays nothing. An
            # empty reply would open the sound device to play nothing, which clicks.
            return None

        since = self._interruptions
        try:
            # In a thread: it takes a few hundred milliseconds, and the shell's
            # frames, the clock and a cancel all wait for the loop.
            made = await asyncio.to_thread(self._voice.speak, short)
        except SpeechError as error:
            # Once per reply, at INFO, with no reply text in it.
            log.info("tts.unavailable", problem=error)
            return None
        # Muted or interrupted while it was being made: there was nothing to stop yet.
        return made if self._interruptions == since else None

    async def play(self, made: Spoken) -> bool | None:
        """Play what `prepare` made.

        Returns:
            Whether it was heard to the end, or None when there is no sound device.
        """
        async with self.around():
            try:
                return await self._playback.play(made)
            except PlaybackError as error:
                log.info("tts.no_device", problem=error)
                return None

    async def say(self, text: str) -> Reply:
        """Speak a reply, or say in the return value that it was not spoken."""
        made = await self.prepare(text)
        finished = None if made is None else await self.play(made)
        if finished is None:
            return Reply(text=text, spoken=False)
        read = short_form(text, self.sentences)
        return Reply(text=text, spoken=True, spoken_text=read if finished else "")
