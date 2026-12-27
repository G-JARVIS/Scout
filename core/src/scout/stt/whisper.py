"""faster-whisper, on the device (T1.5).

`02-architecture.md` names faster-whisper with an int8 base or small model:
fast on a CPU, and offline, which is the point — nothing on this route leaves
the laptop.

Three things in here are decisions rather than plumbing.

**The model is loaded from Scout's models folder, not downloaded by the
engine.** faster-whisper will happily fetch a model from Hugging Face on first
use, into its own cache. Every other model Scout loads is pinned by digest in
`models.toml` (ADR 0007, `04-security-privacy.md`), and a speech model — 145 MB
of weights that decide what the user is taken to have said — is not the one to
make an exception for. `local_files_only` keeps the engine honest.

**Transcription runs in a thread.** The core is one asyncio loop serving IPC;
a second of CPU-bound decoding on that loop would stop the orb animating, the
shell's messages arriving, and a cancel from being heard.

**Audio is int16 on the way in and float32 on the way to the engine.** The
capture path speaks int16 because that is what the microphone and the voice
detector use; Whisper wants [-1, 1] floats.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import TYPE_CHECKING, Final

import numpy as np

from scout.audio.format import FORMAT, AudioFormat
from scout.config import Settings, app_paths
from scout.log import get_logger
from scout.models import ModelChangedError, refuse_if_changed
from scout.native import set_for
from scout.stt.base import (
    Segment,
    Transcript,
    TranscriptionError,
    confidence_of,
    language_of,
)
from scout.stt.hinglish import HINT

if TYPE_CHECKING:  # pragma: no cover - imported for types only
    from faster_whisper import WhisperModel

__all__ = [
    "COMPUTE_TYPE",
    "DEFAULT_SIZE",
    "HINGLISH_HINT",
    "MODEL_DIR_NAME",
    "MODEL_FILES",
    "MODEL_SIZES",
    "FasterWhisper",
    "engine_code",
    "engine_language",
    "hint_for",
    "model_dir_name",
    "model_path",
]

log = get_logger(__name__)

MODEL_SIZES: Final = ("tiny", "base", "small")
"""Sizes `settings.stt_model` accepts. Only `base` is pinned in `models.toml`
today: it is the default, and the size the budget was measured against. A
larger one is a deliberate choice that has to be pinned first, which is why
asking for an unpinned size fails with the fetcher named rather than silently
downloading weights nobody reviewed.

Always the multilingual weights, never `.en`: Hinglish needs them.
"""

DEFAULT_SIZE: Final = "base"


def model_dir_name(size: str = DEFAULT_SIZE) -> str:
    """The folder a size lives in, under Scout's models directory."""
    return f"whisper-{size}"


MODEL_DIR_NAME: Final = model_dir_name()

MODEL_FILES: Final = (
    "config.json",
    "model.bin",
    "tokenizer.json",
    "vocabulary.txt",
)
"""Every file the engine needs. A model is a folder, not a file.

These four are what the published CTranslate2 conversion contains; a folder
missing any of them is reported by name rather than failing inside the engine.
"""

COMPUTE_TYPE: Final = "int8"
"""Quantised weights, as the architecture requires: the difference between
fitting the budget on a laptop CPU and not."""

BEAM_SIZE: Final = 1
"""Greedy decoding. Beam search costs more time than the accuracy is worth at
five seconds of audio, and the budget is 900 ms."""

TEMPERATURE: Final = 0.0
"""One decode, and always the same words for the same audio. Left to itself the
engine answers its own doubt by decoding up to five times more, each a wilder
guess than the last -- on a command that is about to be acted on. Being unsure
is what `confidence` is for."""

LOOPING: Final = 2.4
"""How well a segment compresses before it is one syllable over and over, which
is what a hum can come out as. The engine's own figure, where it would have
started guessing; here it is nothing heard. Speech is around 1."""

LANGUAGE_CODES: Final = {"en": "en", "hi": "hi", "hinglish": "en"}
"""What the user speaks, to an engine code. Hinglish has none: it is decoded as
English with the Hinglish hint, which writes Hindi words in Latin letters, as the
phrases of the plugins are (F2 §10). Anything else lets Whisper decide."""


HINGLISH_HINT: Final = HINT
"""The vocabulary the decoder is biased towards, from `hinglish.py`.

Whisper leans towards English spellings of Hindi words without it — "cholo" for
"kholo" — and a misspelled verb is a command the router cannot match. It is not
used when a language is forced: see `hint_for`.
"""


def hint_for(language: str | None, hint: str | None = HINGLISH_HINT) -> str | None:
    """The initial prompt to decode with, if any.

    None for one language: somebody who set `language = "en"` asked for English,
    and seeding Hindi words would work against them.
    """
    return hint if language in {None, "hinglish"} else None


def engine_code(language: str | None) -> str | None:
    """The code to decode with, or None to let the engine work it out first."""
    return LANGUAGE_CODES.get(language or "")


def model_path(size: str = DEFAULT_SIZE) -> Path:
    """Where `scripts/fetch_models.py` installs the speech model."""
    return app_paths().models_dir / model_dir_name(size)


class FasterWhisper:
    """On-device transcription.

    Args:
        directory: The model folder. Defaults to Scout's models folder.
        compute_type: Quantisation. `int8` unless a measurement says otherwise.
        audio_format: Must be 16 kHz mono; Whisper knows no other rate.

    Raises:
        TranscriptionError: The model folder is incomplete, or the engine is
            not installed. The message names the fetcher, because a fresh clone
            has no models at all.
    """

    def __init__(
        self,
        directory: Path | None = None,
        *,
        size: str = DEFAULT_SIZE,
        compute_type: str = COMPUTE_TYPE,
        audio_format: AudioFormat = FORMAT,
        hint: str | None = HINGLISH_HINT,
    ) -> None:
        if size not in MODEL_SIZES:
            raise TranscriptionError(f"{size!r} is not a Whisper size. Use one of {MODEL_SIZES}.")

        if audio_format.sample_rate != FORMAT.sample_rate:
            raise TranscriptionError(
                f"Whisper is trained at {FORMAT.sample_rate} Hz, not {audio_format.sample_rate} Hz"
            )

        self._directory = directory or model_path(size)
        self._format = audio_format
        self._compute_type = compute_type
        self._hint = hint

        missing = [name for name in MODEL_FILES if not (self._directory / name).is_file()]
        if missing:
            raise TranscriptionError(
                f"the speech model in {self._directory} is missing {', '.join(missing)}. "
                "Run python scripts/fetch_models.py to download it.",
                code="model_missing",
            )
        try:
            refuse_if_changed(self._directory)
        except ModelChangedError as error:
            raise TranscriptionError(str(error), code="model_missing") from error

        try:
            # Intel's maths library sets 900 MB aside as it starts. The one the
            # engine has otherwise is as fast here (F2 §10), and which of them it
            # is to be is read as the engine is imported.
            with set_for("CT2_USE_MKL", "0"):
                from faster_whisper import WhisperModel  # noqa: PLC0415 - costs a second to import
        except ImportError as exc:  # pragma: no cover - the dependency is declared
            raise TranscriptionError(
                "faster-whisper is required for transcription", code="model_missing"
            ) from exc

        try:
            self._model: WhisperModel = WhisperModel(
                str(self._directory),
                device="cpu",
                compute_type=compute_type,
                local_files_only=True,
            )
        except Exception as exc:
            raise TranscriptionError(
                f"the speech model in {self._directory} would not load"
            ) from exc

        log.debug("stt.loaded", model=self.name, compute_type=compute_type)

    @property
    def name(self) -> str:
        return f"{self._directory.name} ({self._compute_type})"

    async def transcribe(
        self, audio: bytes | bytearray, *, language: str | None = None
    ) -> Transcript:
        """Transcribe one capture.

        Silence is answered with an empty transcript rather than an error: the
        turn ends with "I didn't catch that" (F2 §4.3). It does not reach the
        engine at all, which is worth more than it sounds: decoding silence was
        measured at over two seconds of CPU to produce no words.
        """
        started = time.perf_counter()
        if not audio.strip(b"\x00"):
            return Transcript(
                text="",
                language="en-IN",
                confidence=0.0,
                stt_ms=(time.perf_counter() - started) * 1000,
                model=self.name,
            )

        samples = np.frombuffer(audio, dtype=np.int16).astype(np.float32) / 32768.0
        segments, detected = await asyncio.to_thread(self._decode, samples, language)

        text = " ".join(segment.text.strip() for segment in segments).strip()
        transcript = Transcript(
            text=text,
            language=language_of(detected, text),
            confidence=confidence_of(segments),
            stt_ms=(time.perf_counter() - started) * 1000,
            model=self.name,
        )
        # The words are not in here: `as_log_fields` leaves them out, and
        # `scout.log` would drop a `text` field above DEBUG anyway.
        log.info("stt.finished", **transcript.as_log_fields())
        log.debug("stt.transcript", text=transcript.text)
        return transcript

    def _decode(self, samples: np.ndarray, language: str | None) -> tuple[list[Segment], str]:
        """The blocking part, run in a thread."""
        try:
            segments, info = self._model.transcribe(
                samples,
                language=engine_code(language),
                beam_size=BEAM_SIZE,
                temperature=TEMPERATURE,
                vad_filter=False,  # the capture path already decided what is speech
                initial_prompt=hint_for(language, self._hint),
            )
            collected = [
                Segment(
                    text=segment.text,
                    start=segment.start,
                    end=segment.end,
                    avg_logprob=segment.avg_logprob,
                    no_speech_prob=segment.no_speech_prob,
                )
                for segment in segments
                if segment.compression_ratio <= LOOPING
            ]
        except Exception as exc:
            raise TranscriptionError(
                "the speech engine failed on a capture", code="internal", retryable=True
            ) from exc
        return collected, str(info.language)


def engine_language(settings: Settings) -> str | None:
    """The language the user named, or None to let the engine decide."""
    return None if settings.language == "auto" else settings.language
