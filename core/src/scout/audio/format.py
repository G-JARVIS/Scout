"""The one audio format the pipeline uses (T1.2).

16 kHz mono 16-bit PCM, in 512-sample frames. Every number here is forced by
something downstream, so none of it is a preference:

* **16 kHz** is what Silero VAD and faster-whisper both expect. Resampling twice
  would cost quality and time for nothing.
* **512 samples** is the window Silero VAD v5 takes at 16 kHz. A different frame
  size means re-chunking before every call.
* **Mono 16-bit** is what every microphone gives and what both models read.

So the frame is 32 ms, which is also a sensible granularity for silence timing.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

__all__ = ["FORMAT", "AudioFormat"]

BYTES_PER_SAMPLE: Final = 2  # int16


@dataclass(frozen=True, slots=True)
class AudioFormat:
    """The format of every frame that crosses the audio package."""

    sample_rate: int = 16_000
    channels: int = 1
    frame_samples: int = 512

    @property
    def frame_bytes(self) -> int:
        return self.frame_samples * self.channels * BYTES_PER_SAMPLE

    @property
    def frame_ms(self) -> float:
        return self.frame_samples * 1000 / self.sample_rate

    def duration_ms(self, audio: bytes) -> float:
        """How long a buffer of this format lasts, in milliseconds."""
        samples = len(audio) / (self.channels * BYTES_PER_SAMPLE)
        return samples * 1000 / self.sample_rate

    def silence(self, frames: int = 1) -> bytes:
        """``frames`` worth of digital silence. Used by tests and by lead-in."""
        return bytes(self.frame_bytes * frames)


FORMAT: Final = AudioFormat()
