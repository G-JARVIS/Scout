# Minimal stubs for faster-whisper, which ships no py.typed marker.
#
# Only what the adapter uses, and only as much of each type as it reads. The
# engine returns a generator of segments and an info object; both carry more
# than this, and the rest is deliberately left out so that using a new field
# means adding it here first.

from collections.abc import Iterable, Iterator
from typing import Any

import numpy as np
import numpy.typing as npt

class Word:
    start: float
    end: float
    word: str
    probability: float

class Segment:
    id: int
    seek: int
    start: float
    end: float
    text: str
    tokens: list[int]
    avg_logprob: float
    compression_ratio: float
    no_speech_prob: float
    words: list[Word] | None
    temperature: float | None

class TranscriptionInfo:
    language: str
    language_probability: float
    duration: float
    duration_after_vad: float
    all_language_probs: list[tuple[str, float]] | None

class WhisperModel:
    def __init__(
        self,
        model_size_or_path: str,
        device: str = ...,
        device_index: int | list[int] = ...,
        compute_type: str = ...,
        cpu_threads: int = ...,
        num_workers: int = ...,
        download_root: str | None = ...,
        local_files_only: bool = ...,
        files: dict[str, Any] | None = ...,
        **kwargs: Any,
    ) -> None: ...
    def transcribe(
        self,
        audio: str | npt.NDArray[np.float32] | Iterable[bytes],
        language: str | None = ...,
        task: str = ...,
        beam_size: int = ...,
        best_of: int = ...,
        temperature: float | list[float] | tuple[float, ...] = ...,
        condition_on_previous_text: bool = ...,
        initial_prompt: str | Iterable[int] | None = ...,
        word_timestamps: bool = ...,
        vad_filter: bool = ...,
        vad_parameters: dict[str, Any] | None = ...,
        without_timestamps: bool = ...,
        **kwargs: Any,
    ) -> tuple[Iterator[Segment], TranscriptionInfo]: ...

__version__: str
