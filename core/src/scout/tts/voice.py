"""The Piper adapter (T1.10).

`02-architecture.md` §4: Piper, because it is offline and fast on CPU. The
voice is a file Scout pins, like the VAD and wake-word models, so a reply is
never a request to someone else's service — F4 §7: "the reply text does not
leave the machine to be spoken".

The import is inside the method, as in the capability modules: a core that
could not start because no voice model had been downloaded would be a worse
failure than a reply that arrives as text. F4 §4.5 and AC5 make that a
**supported** state rather than an error — "If the speech engine fails, the
reply is still delivered as text and the failure is logged once".
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Protocol, runtime_checkable

import numpy as np
from numpy.typing import NDArray

from scout.config import app_paths
from scout.log import get_logger
from scout.models import ModelChangedError, refuse_if_changed

__all__ = [
    "DEFAULT_VOICE",
    "SAMPLE_RATE",
    "PiperTts",
    "SpeechError",
    "Spoken",
    "Voice",
    "default_voice_path",
]

log = get_logger(__name__)

DEFAULT_VOICE: Final = "en_US-lessac-medium.onnx"
"""The voice shipped with v0.1.

Pinned by name rather than downloaded on demand, for the reason ADR 0005 gives
about models in general: a voice that changes under a release changes what
Scout sounds like without anyone deciding to.
"""

SAMPLE_RATE: Final = 22_050
"""Piper's medium voices synthesise at 22.05 kHz, not the 16 kHz the capture
path uses. The two rates belong to different directions and are not the same
number by accident."""


class SpeechError(RuntimeError):
    """Synthesis is unavailable or failed.

    Always recoverable by showing the text, which is what F4 §4.5 requires.
    """


@dataclass(frozen=True, slots=True)
class Spoken:
    """One synthesised reply, ready to play."""

    samples: NDArray[np.float32]
    sample_rate: int

    @property
    def seconds(self) -> float:
        return len(self.samples) / self.sample_rate


@runtime_checkable
class Voice(Protocol):
    """Anything that can turn text into audio."""

    def speak(self, text: str) -> Spoken:
        """Synthesise, or raise :class:`SpeechError`."""
        ...


def default_voice_path() -> Path:
    """Where the pinned voice lives."""
    return app_paths().models_dir / DEFAULT_VOICE


class PiperTts:
    """Piper, loaded once and kept.

    Loading is the expensive part — F4 §10 gives first audio 300 ms, and the
    model cannot be read inside that — so the first reply pays for it and the
    rest do not.
    """

    def __init__(
        self, model_path: Path | None = None, *, rate: Callable[[], float] = lambda: 1.0
    ) -> None:
        """
        Args:
            model_path: The voice. The pinned one by default.
            rate: How fast to speak, 1 being the voice's own speed. Asked for each
                time, because the user may change it between two replies.
        """
        self._model_path = model_path or default_voice_path()
        self._rate = rate
        self._voice: object | None = None

    @property
    def model_path(self) -> Path:
        return self._model_path

    def available(self) -> bool:
        """Whether there is a voice model to load at all."""
        return self._model_path.is_file()

    def speak(self, text: str) -> Spoken:
        """Synthesise one reply.

        Raises:
            SpeechError: The model is missing, Piper is not installed, or
                synthesis failed. Every one of them is answered the same way:
                the reply is shown instead of spoken.
        """
        if not text.strip():
            raise SpeechError("there is nothing to say")

        voice = self._load()
        from piper_tts import SynthesisConfig  # noqa: PLC0415 - see the module docstring

        try:
            # Piper yields a chunk per sentence; the reply is two at most.
            pace = SynthesisConfig(length_scale=1 / self._rate())
            chunks = list(voice.synthesize(text, pace))  # type: ignore[attr-defined]
        except Exception as error:
            raise SpeechError(f"the speech engine failed: {error}") from error

        if not chunks:
            raise SpeechError("the speech engine produced no audio")

        samples = np.concatenate([chunk.audio_float_array for chunk in chunks]).astype(np.float32)
        rate = int(chunks[0].sample_rate)
        log.info("tts.synthesised", seconds=round(len(samples) / rate, 2), rate=rate)
        return Spoken(samples=samples, sample_rate=rate)

    def _load(self) -> object:
        if self._voice is not None:
            return self._voice
        if not self.available():
            raise SpeechError(f"no voice model at {self._model_path}; run scripts/fetch_models.py")
        try:
            refuse_if_changed(self._model_path, Path(f"{self._model_path}.json"))
        except ModelChangedError as error:
            raise SpeechError(str(error)) from error
        try:
            from piper_tts import PiperVoice  # noqa: PLC0415 - see the module docstring
        except ImportError as error:  # pragma: no cover - the wheel is a dependency
            raise SpeechError("piper is not installed") from error

        try:
            self._voice = PiperVoice.load(self._model_path)
        except Exception as error:
            raise SpeechError(f"the voice model could not be loaded: {error}") from error
        log.info("tts.loaded", voice=self._model_path.name)
        return self._voice
