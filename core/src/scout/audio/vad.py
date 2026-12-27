"""Voice activity detection (T1.2).

Silero VAD, run through onnxruntime rather than torch: the model is 1.8 MB and
the runtime is a few hundred, where torch is gigabytes — on a laptop that also
has to run speech-to-text, that difference is the whole budget.

The detector is behind a protocol because the capture state machine is the part
with the rules in it, and those rules have to be testable without a model, a
microphone or a download. A test that needs real audio to prove a 0.8 s timeout
is a test nobody runs.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final, Protocol, runtime_checkable

import numpy as np
import numpy.typing as npt

from scout.audio.format import FORMAT, AudioFormat
from scout.config import app_paths
from scout.log import get_logger
from scout.models import ModelChangedError, refuse_if_changed

__all__ = [
    "MODEL_FILENAME",
    "SileroVad",
    "VadError",
    "VoiceActivityDetector",
    "default_model_path",
]

log = get_logger(__name__)

MODEL_FILENAME: Final = "silero_vad.onnx"


def default_model_path() -> Path:
    """Where `scripts/fetch_models.py` puts the model."""
    return app_paths().models_dir / MODEL_FILENAME


DEFAULT_THRESHOLD: Final = 0.5


class VadError(Exception):
    """The detector could not be loaded or run."""


@runtime_checkable
class VoiceActivityDetector(Protocol):
    """Decides whether one frame holds speech."""

    def is_speech(self, frame: bytes) -> bool: ...

    def reset(self) -> None:
        """Forget the previous utterance. Called at the start of each capture."""
        ...


class SileroVad:
    """Silero VAD v5 over onnxruntime.

    The model is stateful: it carries a hidden state between frames, which is
    why `reset` exists and why one instance must not be shared between two
    captures running at once.
    """

    def __init__(
        self,
        model_path: Path | None = None,
        *,
        threshold: float = DEFAULT_THRESHOLD,
        audio_format: AudioFormat = FORMAT,
    ) -> None:
        # Default to where the fetcher installs it, so the common case needs no
        # path and the tests can still point somewhere else.
        model_path = model_path or default_model_path()
        if not model_path.is_file():
            raise VadError(
                f"{model_path} is missing. Run python scripts/fetch_models.py to download it."
            )
        try:
            refuse_if_changed(model_path)
        except ModelChangedError as error:
            raise VadError(str(error)) from error

        try:
            # Imported here rather than at module level: onnxruntime costs
            # hundreds of milliseconds to load, and a core that never captures
            # audio should not pay it.
            import onnxruntime  # noqa: PLC0415
        except ImportError as exc:  # pragma: no cover - the dependency is declared
            raise VadError("onnxruntime is required for voice activity detection") from exc

        self._format = audio_format
        self._threshold = threshold

        options = onnxruntime.SessionOptions()
        # One thread: the detector runs on 32 ms frames, where thread hand-off
        # costs more than the work itself, and the laptop needs its cores.
        options.inter_op_num_threads = 1
        options.intra_op_num_threads = 1
        self._session = onnxruntime.InferenceSession(
            str(model_path),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        self._state: npt.NDArray[np.float32] = self._empty_state()
        log.debug("vad.loaded", model=model_path.name, threshold=threshold)

    def _empty_state(self) -> npt.NDArray[np.float32]:
        # Silero v5 keeps a (2, 1, 128) hidden state between frames.
        return np.zeros((2, 1, 128), dtype=np.float32)

    def reset(self) -> None:
        self._state = self._empty_state()

    def probability(self, frame: bytes) -> float:
        """How likely this frame is to hold speech, between 0 and 1."""
        if len(frame) != self._format.frame_bytes:
            raise VadError(
                f"a frame must be {self._format.frame_bytes} bytes, this one is {len(frame)}"
            )

        samples = np.frombuffer(frame, dtype=np.int16)
        # int16 to float in [-1, 1], which is what the model was trained on.
        audio = (samples.astype(np.float32) / 32768.0).reshape(1, -1)

        try:
            output, self._state = self._session.run(
                None,
                {
                    "input": audio,
                    "state": self._state,
                    "sr": np.array(self._format.sample_rate, dtype=np.int64),
                },
            )
        except Exception as exc:  # onnxruntime raises its own exception types
            raise VadError("the voice detector failed on a frame") from exc

        return float(output[0][0])

    def is_speech(self, frame: bytes) -> bool:
        return self.probability(frame) >= self._threshold
