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

from dataclasses import dataclass

from scout.log import get_logger
from scout.tts.playback import Playback, PlaybackError
from scout.tts.reply import short_form
from scout.tts.voice import SpeechError, Voice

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
            self._playback.stop()
        log.info("tts.mute_changed", muted=muted)

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        if not enabled:
            self._playback.stop()

    def interrupt(self) -> None:
        """Barge-in: a new trigger, or `cancel`, while Scout is speaking."""
        self._playback.stop()

    async def say(self, text: str) -> Reply:
        """Speak a reply, or explain in the return value why it was not spoken.

        Never raises for a speech problem: a reply the user cannot hear is
        still a reply they can read, and that is the whole of F4 §4.5.
        """
        if self._muted or not self._enabled:
            # Not synthesised at all, and not kept: unmuting replays nothing.
            return Reply(text=text, spoken=False)

        short = short_form(text)
        if not short.strip():
            # Checked here rather than left to the engine: whether a voice
            # refuses empty text is the voice's business, and a Scout that
            # opened a sound device to play nothing would still make the
            # speakers click.
            return Reply(text=text, spoken=False)
        try:
            spoken = self._voice.speak(short)
        except SpeechError as error:
            # Once per reply, at INFO, with no reply text in it.
            log.info("tts.unavailable", problem=str(error))
            return Reply(text=text, spoken=False)

        try:
            finished = await self._playback.play(spoken)
        except PlaybackError as error:
            log.info("tts.no_device", problem=str(error))
            return Reply(text=text, spoken=False)

        return Reply(text=text, spoken=True, spoken_text=short if finished else "")
