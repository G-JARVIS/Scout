"""Audio: capture, voice activity detection and, later, the wake word.

`02-architecture.md` §3 gives this package the microphone, voice detection and
the wake word. T1.2 is the first two; the wake word is T1.3 and T1.4.

The rule the whole package exists to keep: **nothing is recorded before a
trigger**. The microphone is opened when a capture starts and closed when it
ends, so an open device always means a capture the user asked for.
"""

from __future__ import annotations

from scout.audio.capture import (
    Capture,
    CaptureLimits,
    CaptureResult,
    MutedError,
    StopReason,
)
from scout.audio.format import FORMAT, AudioFormat
from scout.audio.source import (
    AudioSource,
    MemorySource,
    MicrophoneError,
    MicrophoneSource,
)
from scout.audio.vad import (
    MODEL_FILENAME,
    SileroVad,
    VadError,
    VoiceActivityDetector,
    default_model_path,
)

__all__ = [
    "FORMAT",
    "MODEL_FILENAME",
    "AudioFormat",
    "AudioSource",
    "Capture",
    "CaptureLimits",
    "CaptureResult",
    "MemorySource",
    "MicrophoneError",
    "MicrophoneSource",
    "MutedError",
    "SileroVad",
    "StopReason",
    "VadError",
    "VoiceActivityDetector",
    "default_model_path",
]
