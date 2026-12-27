"""The wake word (T1.3).

openWakeWord's models, run here rather than through its package: three ONNX
graphs in a row, which is the same thing the package does and the same thing
this core already does for Silero. The reasoning is in
`docs/adr/0007-run-the-wake-word-models-directly.md`; the short version is that
the package would add scipy, scikit-learn, tqdm and requests to a core that
needs none of them, and would download its own models past the digest check
every other model goes through.

The chain, per 80 ms of audio:

    1280 int16 samples
      -> melspectrogram.onnx  -> 8 mel frames of 32 bins
      -> embedding_model.onnx -> one 96-value embedding per 76 mel frames
      -> the wake-word model  -> one score per 16 embeddings

Nothing in it is buffered beyond what the next stage needs: the audio buffer
holds under one chunk, the mel buffer holds one embedding window, and the
embedding buffer holds 16. That is what `F1-activation.md` §7 means by a buffer
that holds "at most the seconds needed to detect the phrase" — about 1.4 s of
derived features, never a recording.
"""

from __future__ import annotations

from collections import deque
from pathlib import Path
from typing import TYPE_CHECKING, Final, Protocol, runtime_checkable

import numpy as np
import numpy.typing as npt

from scout.audio.format import FORMAT, AudioFormat
from scout.config import Settings, app_paths
from scout.config.settings import WakeWordChoice, WakeWordKind
from scout.log import get_logger
from scout.models import ModelChangedError, refuse_if_changed

if TYPE_CHECKING:  # pragma: no cover - imported for types only
    import onnxruntime

__all__ = [
    "BUNDLED_MODEL",
    "BUNDLED_MODELS",
    "CUSTOM_MODEL_HINT",
    "DEFAULT_THRESHOLD",
    "FALLBACK_MODEL",
    "FEATURE_MODELS",
    "SCOUT_MODEL",
    "OpenWakeWord",
    "WakeWordDetector",
    "WakeWordError",
    "detector_for",
    "resolve_model",
]

log = get_logger(__name__)

#: The two models every wake word shares: audio to mel, mel to embedding.
FEATURE_MODELS: Final = ("melspectrogram.onnx", "embedding_model.onnx")

#: The trained "Hey Scout" model (T1.33). Produced by
#: `scripts/train_wake_word.py` from synthetic speech and placed in the models
#: folder beside the downloaded ones. It is not in `models.toml`: it is built
#: rather than fetched, so there is no URL and no digest for the fetcher to
#: check -- the thing that vouches for it is the script that made it.
SCOUT_MODEL: Final = "hey_scout.onnx"

#: openWakeWord's pretrained "Hey Jarvis". The fallback: a machine where the
#: custom model has not been built still has a wake word, and says in the log
#: which phrase it is listening for, because "Hey Scout" silently not working
#: is worse than "Hey Jarvis" working.
FALLBACK_MODEL: Final = "hey_jarvis_v0.1.onnx"

#: What `wake_word = "bundled"` resolves to, newest first.
BUNDLED_MODELS: Final = (SCOUT_MODEL, FALLBACK_MODEL)

BUNDLED_MODEL: Final = FALLBACK_MODEL
"""Deprecated name for `FALLBACK_MODEL`; kept so settings and tests that named
it keep working."""

CUSTOM_MODEL_HINT: Final = (
    "Put the model in Scout's models folder and set wake_word = "
    '"custom:<file>.onnx" in config.toml.'
)

DEFAULT_THRESHOLD: Final = 0.5
"""openWakeWord's own default. Lower hears more and interrupts more."""

CHUNK_SAMPLES: Final = 1280
"""80 ms at 16 kHz: what the mel stage is fed at a time."""

MEL_WINDOW: Final = 76
"""Mel frames the embedding model takes, which is 760 ms of audio."""

MEL_STEP: Final = 8
"""Mel frames one 80 ms chunk produces, and so the embedding hop."""

MEL_HOP_SAMPLES: Final = 160
"""10 ms: the mel stage's hop, and the reason for the overlap below."""

MEL_CONTEXT_SAMPLES: Final = MEL_HOP_SAMPLES * 3
"""Samples of the previous chunk fed in again with the next one.

Measured, not guessed: 1280 samples alone give the mel stage enough for five
frames, and 1280 with these 480 in front give eight. Without the overlap a chunk
loses three frames, the pipeline needs half as much audio again before it can
score, and a phrase shorter than that is never heard at all.
"""

MEL_BINS: Final = 32
EMBEDDING_FEATURES: Final = 96
EMBEDDING_WINDOW: Final = 16
"""Embeddings the wake-word model takes: about 1.4 s of speech."""

_MEL_SCALE: Final = 10.0
_MEL_OFFSET: Final = 2.0
"""openWakeWord trains on `mel / 10 + 2`; the models expect that, not raw mel."""


class WakeWordError(Exception):
    """The wake word could not be loaded or run."""


@runtime_checkable
class WakeWordDetector(Protocol):
    """What the listener needs. Implemented by [`OpenWakeWord`][] and by fakes.

    Deliberately a verdict rather than a score: the threshold belongs to the
    detector, which knows what its own numbers mean, and a listener that
    compared scores itself would be a second place to get that wrong.

    A detector is stateful and belongs to one listener.
    """

    def is_wake_word(self, frame: bytes) -> bool: ...

    def reset(self) -> None: ...


def model_dir() -> Path:
    """Where `scripts/fetch_models.py` installs the models."""
    return app_paths().models_dir


class OpenWakeWord:
    """openWakeWord's three-stage pipeline over onnxruntime.

    Args:
        model: The wake-word model's file name or full path. Defaults to the
            bundled "Hey Jarvis" until "Hey Scout" is trained.
        threshold: Score above which a frame counts as the wake word.
        audio_format: Must be 16 kHz mono; the models know no other rate.

    Raises:
        WakeWordError: A model file is missing, or onnxruntime is unavailable.
    """

    def __init__(
        self,
        model: str | Path = BUNDLED_MODEL,
        *,
        threshold: float = DEFAULT_THRESHOLD,
        audio_format: AudioFormat = FORMAT,
    ) -> None:
        if audio_format.sample_rate != FORMAT.sample_rate:
            raise WakeWordError(
                f"the wake-word models are trained at {FORMAT.sample_rate} Hz, "
                f"not {audio_format.sample_rate} Hz"
            )

        try:
            # Loaded here rather than at module level: onnxruntime costs
            # hundreds of milliseconds, and a user with the wake word off
            # should not pay it.
            import onnxruntime  # noqa: F401, PLC0415 - checked here, used in _load
        except ImportError as exc:  # pragma: no cover - the dependency is declared
            raise WakeWordError("onnxruntime is required for the wake word") from exc

        self._format = audio_format
        self._threshold = threshold

        mel_path, embedding_path = (model_dir() / name for name in FEATURE_MODELS)
        wake_path = Path(model) if Path(model).is_absolute() else model_dir() / model

        self._mel_session = self._load(mel_path)
        self._embedding_session = self._load(embedding_path)
        self._wake_session = self._load(wake_path)
        self._name = wake_path.stem

        self._pending = bytearray()
        self._context = b""
        self._mel_frames: deque[npt.NDArray[np.float32]] = deque(maxlen=MEL_WINDOW + MEL_STEP)
        self._embeddings: deque[npt.NDArray[np.float32]] = deque(maxlen=EMBEDDING_WINDOW)
        self.reset()

        log.debug("wake_word.loaded", model=wake_path.name, threshold=threshold)

    @staticmethod
    def _load(path: Path) -> onnxruntime.InferenceSession:
        if not path.is_file():
            raise WakeWordError(
                f"{path.name} is missing. Run python scripts/fetch_models.py to download it."
            )
        try:
            refuse_if_changed(path)
        except ModelChangedError as error:
            raise WakeWordError(str(error)) from error

        import onnxruntime  # noqa: PLC0415

        options = onnxruntime.SessionOptions()
        # One thread each: these graphs are small, and a laptop running a
        # detector in the background should not take a core to do it.
        options.inter_op_num_threads = 1
        options.intra_op_num_threads = 1
        try:
            return onnxruntime.InferenceSession(
                str(path), sess_options=options, providers=["CPUExecutionProvider"]
            )
        except Exception as exc:
            raise WakeWordError(f"{path.name} could not be loaded") from exc

    @property
    def name(self) -> str:
        """The wake-word model's name, for logs and the settings screen."""
        return self._name

    def reset(self) -> None:
        """Forget everything heard so far and start from primed silence.

        Called when the listener disarms, so a phrase half-heard before a mute
        cannot complete itself after the mute is lifted.

        Priming matters as much as clearing. The decision window is about 1.4 s
        of audio; an empty pipeline cannot score until it has that much, so the
        first second and a half after arming would be deaf, and a clip shorter
        than the window would never be scored at all. Filling the buffers with
        silence — which is what openWakeWord's zero-filled buffers amount to —
        means the detector is listening from the first frame. It costs about ten
        milliseconds, once.
        """
        self._pending.clear()
        self._mel_frames.clear()
        self._embeddings.clear()
        self._context = bytes(MEL_CONTEXT_SAMPLES * 2)

        silence = bytes(CHUNK_SAMPLES * 2)
        for _ in range(MEL_WINDOW):  # a generous cap; it fills in about 18
            if len(self._embeddings) == EMBEDDING_WINDOW:
                return
            self._consume_chunk(silence)

        raise WakeWordError("the pipeline did not fill: a model is not what it claims to be")

    def score(self, frame: bytes) -> float | None:
        """Feed one frame of audio and return the newest score.

        Returns None while the pipeline is still filling: the first score needs
        about 1.4 s of audio, after which there is one per 80 ms.
        """
        self._pending.extend(frame)
        newest: float | None = None

        while len(self._pending) >= CHUNK_SAMPLES * 2:
            chunk = bytes(self._pending[: CHUNK_SAMPLES * 2])
            del self._pending[: CHUNK_SAMPLES * 2]
            # Not `or`: a score of exactly 0.0 is a real answer, and `or` would
            # throw it away and report the previous chunk's instead.
            score = self._consume_chunk(chunk)
            if score is not None:
                newest = score

        return newest

    def is_wake_word(self, frame: bytes) -> bool:
        """Whether this frame completed the wake word."""
        score = self.score(frame)
        return score is not None and score >= self._threshold

    def _consume_chunk(self, chunk: bytes) -> float | None:
        for mel_frame in self._melspectrogram(chunk):
            self._mel_frames.append(mel_frame)

        newest: float | None = None
        while len(self._mel_frames) >= MEL_WINDOW:
            window = np.stack([self._mel_frames[index] for index in range(MEL_WINDOW)])
            for _ in range(MEL_STEP):
                self._mel_frames.popleft()
            self._embeddings.append(self._embed(window))

            if len(self._embeddings) == EMBEDDING_WINDOW:
                newest = self._predict()

        return newest

    def _melspectrogram(self, chunk: bytes) -> npt.NDArray[np.float32]:
        # The models are trained on int16 values as floats, not on audio scaled
        # to [-1, 1]: dividing here would quietly halve every score.
        samples = np.frombuffer(self._context + chunk, dtype=np.int16).astype(np.float32)[None, :]
        self._context = chunk[-MEL_CONTEXT_SAMPLES * 2 :]
        output = self._run(self._mel_session, samples)
        # (1, 1, frames, 32) -> (frames, 32), in the scale the next stage wants.
        return (output.squeeze(axis=(0, 1)) / _MEL_SCALE) + _MEL_OFFSET

    def _embed(self, window: npt.NDArray[np.float32]) -> npt.NDArray[np.float32]:
        shaped = window.reshape(1, MEL_WINDOW, MEL_BINS, 1).astype(np.float32)
        return self._run(self._embedding_session, shaped).reshape(EMBEDDING_FEATURES)

    def _predict(self) -> float:
        features = np.stack(list(self._embeddings)).reshape(1, EMBEDDING_WINDOW, EMBEDDING_FEATURES)
        return float(self._run(self._wake_session, features.astype(np.float32)).item(0))

    @staticmethod
    def _run(
        session: onnxruntime.InferenceSession, value: npt.NDArray[np.float32]
    ) -> npt.NDArray[np.float32]:
        name = session.get_inputs()[0].name
        try:
            output = session.run(None, {name: value})[0]
        except Exception as exc:
            raise WakeWordError("the wake word failed on a frame") from exc
        return np.asarray(output, dtype=np.float32)


def resolve_model(choice: WakeWordChoice) -> Path | None:
    """The model file a setting points at, or None when the wake word is off.

    Raises:
        WakeWordError: A custom model is named but is not in the models folder.
            The message names the folder and the file, because the usual cause
            is a model that was trained elsewhere and never copied over.
    """
    if choice.kind is WakeWordKind.OFF:
        return None
    if choice.kind is WakeWordKind.BUNDLED:
        return _bundled()

    assert choice.file is not None  # noqa: S101 - WakeWordChoice guarantees it
    path = model_dir() / choice.file
    if not path.is_file():
        raise WakeWordError(f"{choice.file} is not in {model_dir()}. {CUSTOM_MODEL_HINT}")
    return path


def _bundled() -> Path:
    """The trained "Hey Scout" model if it has been built, else "Hey Jarvis".

    Returning the fallback's path when neither exists is deliberate: the
    detector then fails with "the model is not in <folder>", which names the
    folder the user has to put a model in. Returning None here would instead
    look like the wake word being switched off.
    """
    folder = model_dir()
    for name in BUNDLED_MODELS:
        path = folder / name
        if path.is_file():
            if name != SCOUT_MODEL:
                log.info("wake_word.fallback_phrase", model=name, wanted=SCOUT_MODEL)
            return path
    return folder / FALLBACK_MODEL


def detector_for(
    settings: Settings, *, threshold: float = DEFAULT_THRESHOLD
) -> OpenWakeWord | None:
    """Build the detector the settings ask for, or None when it is off.

    Off is the one case that loads nothing at all: no model, no onnxruntime, no
    audio (`F1-activation.md` AC6). That is why this returns None rather than a
    detector that always answers no — a detector that exists is a detector that
    could be armed by mistake.
    """
    choice = settings.wake_word_choice
    path = resolve_model(choice)
    if path is None:
        log.info("wake_word.off")
        return None

    detector = OpenWakeWord(path, threshold=threshold)
    log.info("wake_word.selected", kind=choice.kind, model=path.name)
    return detector
