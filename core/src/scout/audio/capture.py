"""The capture state machine (T1.2).

`02-architecture.md` §4 and F1: a capture ends when the trigger is released,
after **0.8 s of silence**, or at the **30 s** hard limit — and the core decides
all three, never the shell (`05-ipc-protocol.md` §5).

Two things worth knowing before reading the loop:

**Timing is counted in samples, not in clock time.** A capture that has taken in
15 000 samples at 16 kHz has 937 ms of audio in it, whatever the laptop was
doing meanwhile. Wall-clock timing would make the 30 s limit depend on load and
make every test a race.

**Silence before speech is not the silence the rule means.** A user who presses
the hotkey and thinks for a second has not finished speaking. The 0.8 s timer
starts at the first speech; before that, a separate, longer patience decides
when nobody is going to say anything. The design spec does not mention this
case — see the open question in `docs/specs/features/F1-activation.md`.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final

from scout.audio.format import FORMAT, AudioFormat
from scout.audio.level import loudness_of_pcm
from scout.audio.source import AudioSource
from scout.audio.vad import VoiceActivityDetector
from scout.log import get_logger

__all__ = [
    "Capture",
    "CaptureLimits",
    "CaptureResult",
    "MutedError",
    "StopReason",
]

log = get_logger(__name__)


class StopReason(StrEnum):
    """Why a capture ended. Recorded, and reported to the shell."""

    REQUESTED = "requested"
    """The trigger was released, or the user pressed stop."""

    SILENCE = "silence"
    """0.8 s of silence after speech."""

    LIMIT = "limit"
    """The 30 s hard limit."""

    NO_SPEECH = "no_speech"
    """Nothing was ever said."""

    CANCELLED = "cancelled"
    """Escape, or a spoken "stop" (T1.32)."""

    SOURCE_ENDED = "source_ended"
    """The device stopped giving frames."""


class MutedError(Exception):
    """A capture was attempted while the microphone is hard-muted."""


@dataclass(frozen=True, slots=True)
class CaptureLimits:
    """The limits a capture runs under.

    Defaults are the architecture's numbers. `no_speech_ms` is this module's own
    decision, marked as such in F1's open questions.
    """

    silence_ms: int = 800
    max_seconds: int = 30
    no_speech_ms: int = 4000

    def __post_init__(self) -> None:
        if self.silence_ms <= 0 or self.max_seconds <= 0 or self.no_speech_ms <= 0:
            raise ValueError("capture limits must be positive")


@dataclass(slots=True)
class CaptureResult:
    """What a capture produced.

    The audio is held in memory and nowhere else: no temporary file, no cache,
    no copy in the database (`04-security-privacy.md` §6). It is a `bytearray`
    rather than `bytes` for one reason — `discard` can overwrite a `bytearray`
    in place. Dropping a reference to immutable `bytes` leaves the recording in
    the process's memory until the garbage collector happens to reuse the page,
    which is not the same thing as discarding it.
    """

    audio: bytearray
    reason: StopReason
    duration_ms: float
    speech_ms: float
    audio_format: AudioFormat = field(default=FORMAT)
    dropped_frames: int = 0

    @property
    def has_speech(self) -> bool:
        return self.speech_ms > 0

    @property
    def discarded(self) -> bool:
        """Whether the audio is gone. The rest of the result outlives it."""
        return len(self.audio) == 0

    def discard(self) -> None:
        """Destroy the audio, keeping the record of what happened.

        Zeroed before it is emptied, so that a reference held anywhere else —
        a frame on a traceback, a slice someone kept — sees silence rather
        than the user's voice. What this cannot reach is a copy made by
        something else: numpy's float32 version inside the engine, or whatever
        an HTTP library buffered. Those are owned by their libraries and are
        released when the call returns; the capture itself is the one copy
        Scout is in a position to destroy, and it does.
        """
        zero_bytes(self.audio)
        self.audio.clear()


_MS_PER_SECOND: Final = 1000


def zero_bytes(buffer: bytearray) -> None:
    """Overwrite a buffer with zeros, in place.

    `buffer[:] = b"\x00" * len(buffer)` would allocate a second copy of the
    recording to do it, so this writes through a memoryview instead.
    """
    if buffer:
        memoryview(buffer)[:] = b"\x00" * len(buffer)


class Capture:
    """One capture, from trigger to stop.

    A capture is used once. The detector carries state between frames, so a
    second run would start from the middle of the last utterance.
    """

    def __init__(
        self,
        source: AudioSource,
        detector: VoiceActivityDetector,
        *,
        limits: CaptureLimits | None = None,
        muted: bool = False,
    ) -> None:
        self._source = source
        self._detector = detector
        self._limits = limits or CaptureLimits()
        self._muted = muted
        self._stop = asyncio.Event()
        self._stop_reason: StopReason = StopReason.REQUESTED
        self._used = False
        self.level = 0.0
        """How loud the last frame was, for the orb. Nothing once it is over."""

    def request_stop(self, reason: StopReason = StopReason.REQUESTED) -> None:
        """End the capture at the next frame boundary and keep the audio."""
        if not self._stop.is_set():
            self._stop_reason = reason
            self._stop.set()

    def cancel(self) -> None:
        """End the capture and throw the audio away (Escape, or "stop")."""
        self.request_stop(StopReason.CANCELLED)

    async def run(self) -> CaptureResult:
        """Record until a limit, a request or the device says otherwise.

        Raises:
            MutedError: The microphone is hard-muted. Nothing is opened: a muted
                Scout is muted in the operating system's eyes too, not only in
                its own.
            RuntimeError: This capture has already been used.
        """
        if self._muted:
            raise MutedError("the microphone is muted")
        if self._used:
            raise RuntimeError("a Capture runs once; make a new one")
        self._used = True

        self._detector.reset()
        audio_format = self._source.audio_format
        max_samples = self._limits.max_seconds * audio_format.sample_rate

        chunks: list[bytes] = []
        samples = 0
        speech_frames = 0
        silence_ms = 0.0
        heard_speech = False
        reason = StopReason.SOURCE_ENDED

        async with self._source as source:
            async for frame in source.frames():
                if self._stop.is_set():
                    reason = self._stop_reason
                    break

                chunks.append(frame)
                self.level = loudness_of_pcm(frame)
                samples += len(frame) // (audio_format.channels * 2)
                frame_ms = audio_format.frame_ms

                if self._detector.is_speech(frame):
                    heard_speech = True
                    speech_frames += 1
                    silence_ms = 0.0
                else:
                    silence_ms += frame_ms

                if heard_speech and silence_ms >= self._limits.silence_ms:
                    reason = StopReason.SILENCE
                    break
                if not heard_speech and samples * _MS_PER_SECOND / audio_format.sample_rate >= (
                    self._limits.no_speech_ms
                ):
                    reason = StopReason.NO_SPEECH
                    break
                if samples >= max_samples:
                    reason = StopReason.LIMIT
                    break

        self.level = 0.0
        audio = bytearray(b"".join(chunks))
        if reason is StopReason.CANCELLED:
            # A cancelled capture keeps nothing: the user said to forget it.
            zero_bytes(audio)
            audio.clear()

        result = CaptureResult(
            audio=audio,
            reason=reason,
            duration_ms=round(samples * _MS_PER_SECOND / audio_format.sample_rate, 3),
            speech_ms=round(speech_frames * audio_format.frame_ms, 3),
            audio_format=audio_format,
            dropped_frames=getattr(source, "dropped_frames", 0),
        )

        log.info(
            "capture.finished",
            reason=result.reason,
            duration_ms=result.duration_ms,
            speech_ms=result.speech_ms,
            dropped_frames=result.dropped_frames,
        )
        return result
