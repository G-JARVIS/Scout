"""Audio: capture, voice activity detection and, later, the wake word.

`02-architecture.md` §3 gives this package the microphone, voice detection and
the wake word. T1.2 is the first two; the wake word is T1.3 and T1.4.

T1.3 adds the wake word: openWakeWord's models run directly, with a gate that
decides when listening is allowed at all.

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
    zero_bytes,
)
from scout.audio.format import FORMAT, AudioFormat
from scout.audio.listener import (
    DisarmedBecause,
    WakeWordGate,
    WakeWordListener,
    WakeWordPolicy,
    policy_for,
)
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
from scout.audio.wake_word import (
    BUNDLED_MODEL,
    FEATURE_MODELS,
    OpenWakeWord,
    WakeWordDetector,
    WakeWordError,
    detector_for,
    resolve_model,
)

__all__ = [
    "BUNDLED_MODEL",
    "FEATURE_MODELS",
    "FORMAT",
    "MODEL_FILENAME",
    "AudioFormat",
    "AudioSource",
    "Capture",
    "CaptureLimits",
    "CaptureResult",
    "DisarmedBecause",
    "MemorySource",
    "MicrophoneError",
    "MicrophoneSource",
    "MutedError",
    "OpenWakeWord",
    "SileroVad",
    "StopReason",
    "VadError",
    "VoiceActivityDetector",
    "WakeWordDetector",
    "WakeWordError",
    "WakeWordGate",
    "WakeWordListener",
    "WakeWordPolicy",
    "default_model_path",
    "detector_for",
    "policy_for",
    "resolve_model",
    "zero_bytes",
]
