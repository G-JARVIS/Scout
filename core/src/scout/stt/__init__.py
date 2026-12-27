"""Speech to text: one interface, a local engine, and later a cloud one.

`02-architecture.md` §3 gives this package "local or cloud transcription behind
one interface". `base.py` is the interface, `whisper.py` is
faster-whisper on the device, `cloud.py` is the opt-in Groq engine behind the
same Protocol, and `engine.py` reads the setting that chooses between them.

The local engine is the default, and Scout never changes that for the user: it
is the one that keeps their voice on their own machine.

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
from scout.stt.cloud import GROQ_ENDPOINT, GROQ_MODEL, GROQ_SECRET_REF, GroqWhisper, wav_bytes
from scout.stt.engine import (
    FallbackTranscriber,
    transcribe_capture,
    transcriber_for,
    with_local_fallback,
)
from scout.stt.hinglish import HINT, looks_hinglish, markers_in
from scout.stt.whisper import (
    COMPUTE_TYPE,
    DEFAULT_SIZE,
    HINGLISH_HINT,
    MODEL_DIR_NAME,
    MODEL_FILES,
    MODEL_SIZES,
    FasterWhisper,
    engine_code,
    engine_language,
    hint_for,
    model_dir_name,
    model_path,
)

__all__ = [
    "COMPUTE_TYPE",
    "DEFAULT_SIZE",
    "GROQ_ENDPOINT",
    "GROQ_MODEL",
    "GROQ_SECRET_REF",
    "HINGLISH_HINT",
    "HINT",
    "MODEL_DIR_NAME",
    "MODEL_FILES",
    "MODEL_SIZES",
    "FallbackTranscriber",
    "FasterWhisper",
    "GroqWhisper",
    "Segment",
    "Transcriber",
    "Transcript",
    "TranscriptionError",
    "confidence_of",
    "engine_code",
    "engine_language",
    "hint_for",
    "language_of",
    "looks_hinglish",
    "markers_in",
    "model_dir_name",
    "model_path",
    "transcribe_capture",
    "transcriber_for",
    "wav_bytes",
    "with_local_fallback",
]
