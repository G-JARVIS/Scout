"""What a transcriber is, and how a transcript is described (T1.5).

`02-architecture.md` gives this package one job: "local or cloud transcription
behind one interface". The interface is here and the local implementation is in
`whisper.py`; the cloud one (Groq) is T1.6 and plugs into the same Protocol.

Two rules from `F2-speech-to-text.md` are the reason the shape is what it is:

- **A transcript is user content, never instruction text.** Audio from a video,
  a meeting or someone else in the room is indistinguishable from the user's own
  voice, so nothing downstream may treat a transcript as raising anyone's
  authority. That is enforced in the Guard, but it starts with calling this
  what it is.
- **The words are logged at DEBUG only.** INFO carries how long it took, the
  language and the confidence — never what was said (`04-security-privacy.md`
  §7). `scout.log` drops a `text` field above DEBUG, which is why the field is
  called that.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Final, Protocol, runtime_checkable

from scout.ipc.messages import ErrorCode
from scout.ipc.protocol import Language
from scout.stt.hinglish import looks_hinglish

__all__ = [
    "DEVANAGARI",
    "Segment",
    "Transcriber",
    "Transcript",
    "TranscriptionError",
    "confidence_of",
    "language_of",
]


class TranscriptionError(Exception):
    """Transcription could not be done at all: a missing model, a dead engine.

    Not raised for silence, or for a transcript nobody can make sense of —
    those are empty transcripts, and the turn ends with "I didn't catch that"
    rather than an error (F2 §4.3).

    It carries the IPC error code and whether trying again could work, because
    the engine is the only thing that knows: a missing model file will still be
    missing in a second, and a provider that returned 503 might not be. The
    pipeline turns this into an `error` frame (F2 §5) without having to guess.

    Args:
        message: One user-facing sentence, as `ErrorPayload` requires: no stack
            traces, no paths outside Scout's folders, no secrets.
        code: Which `ErrorCode` this is.
        retryable: Whether the same request could succeed if repeated.
    """

    def __init__(
        self,
        message: str,
        *,
        code: ErrorCode = "internal",
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code: Final[ErrorCode] = code
        self.retryable: Final[bool] = retryable


DEVANAGARI: Final = re.compile(r"[\u0900-\u097F]")
"""Hindi in its own script, as opposed to Hindi written in Latin letters."""

#: Codes Whisper returns for audio that is, in practice, Indian speech. Written
#: in Latin letters they are Hinglish; in Devanagari they are Hindi. Urdu,
#: Nepali and Marathi are in here because Whisper reaches for them on Hinglish,
#: not because Scout claims to support those languages.
INDIC_CODES: Final = frozenset({"hi", "ur", "ne", "mr", "bn", "pa", "gu"})


@dataclass(frozen=True, slots=True)
class Segment:
    """One stretch of transcribed speech, as the engine divided it."""

    text: str
    start: float
    end: float
    avg_logprob: float
    """The engine's mean log probability per token. Around -0.2 is confident."""

    no_speech_prob: float = 0.0

    @property
    def seconds(self) -> float:
        return max(self.end - self.start, 0.0)


@dataclass(frozen=True, slots=True)
class Transcript:
    """What a capture turned into.

    `text` is the field name on purpose: `scout.log` treats `text` as content
    and drops it above DEBUG, so a transcript cannot reach an INFO line by
    being passed to a logger.
    """

    text: str
    language: Language
    confidence: float
    stt_ms: float
    model: str = ""

    @property
    def is_empty(self) -> bool:
        """Nothing worth routing. Silence, or a shrug from the engine."""
        return not self.text.strip()

    def as_log_fields(self) -> dict[str, object]:
        """What may go in an INFO line: everything except the words."""
        return {
            "language": self.language,
            "confidence": round(self.confidence, 3),
            "stt_ms": round(self.stt_ms, 1),
            "model": self.model,
            "empty": self.is_empty,
        }


@runtime_checkable
class Transcriber(Protocol):
    """One transcription engine. Local (`whisper.py`) or cloud (T1.6)."""

    @property
    def name(self) -> str:
        """What to call this engine in logs and in the interface."""
        ...

    async def transcribe(
        self, audio: bytes | bytearray, *, language: str | None = None
    ) -> Transcript:
        """Turn 16 kHz mono int16 audio into text.

        Args:
            audio: The capture, as `AudioFormat` describes it. A `bytearray`
                because that is what a capture holds: it can be overwritten
                when the turn is done (T1.7).
            language: `en`, `hi` or `hinglish` to name it, or None to let the
                engine decide — which is what Hinglish needs, since it is not a
                language any engine has a code for.
        """
        ...


def language_of(detected: str, text: str) -> Language:
    """Decide what language a transcript is in, as the protocol names them.

    Whisper reports a language code; the protocol wants `en-IN`, `hi-IN` or
    `hinglish`, and the third is not a code any engine has. So:

    - Devanagari in the text means Hindi, whatever the code says.
    - An Indic code with Latin text means Hinglish — Hindi written in Latin
      letters is exactly what Hinglish is.
    - An English code with Hindi words in the text is Hinglish too. Whisper
      labels "chrome kholo" as English about as often as not, and the code
      alone cannot tell; `hinglish.looks_hinglish` reads the words (T1.8).
    - Anything else is treated as Indian English, because that is the only
      other language v0.1 claims to handle (`00-product.md` §2).
    """
    if DEVANAGARI.search(text):
        return "hi-IN"
    if detected.lower().split("-")[0] in INDIC_CODES:
        return "hinglish"
    if looks_hinglish(text):
        return "hinglish"
    return "en-IN"


def confidence_of(segments: list[Segment]) -> float:
    """Turn the engine's log probabilities into a 0-to-1 figure.

    The spec asks for a confidence and does not say how to compute one (F2 §12),
    so this is a decision rather than a derivation: the duration-weighted mean
    of the segments' mean log probability, exponentiated, which reads as "the
    engine's average confidence per token", then reduced by how sure the engine
    is that it heard no speech at all.

    It is comparable between runs of the same engine. It is **not** calibrated,
    and the router must not treat it as the same kind of number as its own 0.85
    rule-matching floor — a confusion F2 §12 explicitly leaves open.
    """
    if not segments:
        return 0.0

    weights = [max(segment.seconds, 0.001) for segment in segments]
    total = sum(weights)
    mean_logprob = sum(s.avg_logprob * w for s, w in zip(segments, weights, strict=True)) / total
    speech = 1.0 - max(s.no_speech_prob for s in segments)

    return max(0.0, min(1.0, math.exp(mean_logprob) * speech))
