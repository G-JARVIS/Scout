"""Speech to text: one interface, a local engine, and later a cloud one.

`02-architecture.md` §3 gives this package "local or cloud transcription behind
one interface". `base.py` is the interface, `whisper.py` is faster-whisper on
the device, and T1.6 adds the opt-in Groq implementation behind the same
Protocol.

The rule that outlives any engine: a transcript is **user content**. Audio
picked up from a video or from someone else in the room is indistinguishable
from the user's own voice, so no transcript raises anyone's authority
(`F2-speech-to-text.md` §6).
"""

from __future__ import annotations

from scout.stt.base import (
    Segment,
    Transcriber,
    Transcript,
    TranscriptionError,
    confidence_of,
    language_of,
)
from scout.stt.whisper import (
    COMPUTE_TYPE,
    DEFAULT_SIZE,
    HINGLISH_HINT,
    MODEL_DIR_NAME,
    MODEL_FILES,
    MODEL_SIZES,
    FasterWhisper,
    engine_language,
    hint_for,
    model_dir_name,
    model_path,
    transcriber_for,
)

__all__ = [
    "COMPUTE_TYPE",
    "DEFAULT_SIZE",
    "HINGLISH_HINT",
    "MODEL_DIR_NAME",
    "MODEL_FILES",
    "MODEL_SIZES",
    "FasterWhisper",
    "Segment",
    "Transcriber",
    "Transcript",
    "TranscriptionError",
    "confidence_of",
    "engine_language",
    "hint_for",
    "language_of",
    "model_dir_name",
    "model_path",
    "transcriber_for",
]
