"""Turning a line into a vector, so that recall is about meaning (T2.18).

`F15-memory.md` §4.3 and `06-data-model.md`: fastembed, 384 dimensions,
`sqlite-vec`. Two things in here are deliberate.

**The model is loaded lazily and in a thread.** fastembed's first call reads a
130 MB ONNX file; doing that while building the core would add it to every
start-up, including the starts where nobody mentions a memory.

**A core with no model still remembers.** The model is downloaded by
`scripts/fetch_models.py`, and on a machine where it has not been, saving a
memory must not fail: the fact is the point, the vector is how it is found
again. `Keeper` falls back to matching the words instead, and says so in the
log rather than pretending the search was clever.

**The files come from `models.toml` and nowhere else (T2.45).** Left to
itself, fastembed downloads the model from Hugging Face at first use --
unpinned, unverified, and at whatever moment somebody first says "remember
this". Every other model Scout loads is pinned by digest and fetched by
`scripts/fetch_models.py`; one model arriving by a different road is the one
worth attacking. So the folder is passed in and fastembed is told to use it
as it stands: if the files are not there, nothing is downloaded and recall
falls back to words.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING, Final, Protocol, runtime_checkable

from scout.log import get_logger
from scout.models import ModelChangedError, refuse_if_changed

if TYPE_CHECKING:  # pragma: no cover - typing only, never imported at runtime
    from fastembed import TextEmbedding

__all__ = ["DIMENSIONS", "FOLDER", "MODEL", "Embedder", "FastEmbedder", "ModelMissingError"]

log = get_logger(__name__)

MODEL: Final = "BAAI/bge-small-en-v1.5"
"""Pinned here, as `F15-memory.md` §12 asks. 384 dimensions, which is what the
`memory_vectors` table declares, and small enough to run on a CPU beside
everything else Scout is doing."""

DIMENSIONS: Final = 384

FOLDER: Final = "bge-small-en-v1.5"
"""The folder under `models/` that `models.toml` fills, and the only place the
weights are read from."""


class ModelMissingError(RuntimeError):
    """The pinned model files are not installed, so there are no vectors."""


@runtime_checkable
class Embedder(Protocol):
    """Anything that can turn a line into a vector of `DIMENSIONS` floats."""

    async def embed(self, text: str) -> list[float]: ...


class FastEmbedder:
    """fastembed, loaded on first use.

    Args:
        folder: The directory holding the model's own files, as `models.toml`
            installs them: `models/bge-small-en-v1.5`. Scout's own folder, so
            that one directory holds everything downloaded at setup and nothing
            arrives in a user's home directory without being asked for. Given
            None, fastembed would fetch the model itself, which is what T2.45
            closed -- so None means the files are simply absent.
        model: The model name. Changing it changes the vectors, which makes
            every stored vector meaningless -- so it is pinned, and a change
            is a migration rather than a setting.
    """

    def __init__(self, *, folder: Path | None = None, model: str = MODEL) -> None:
        self._folder = folder
        self._model_name = model
        self._model: TextEmbedding | None = None

    @property
    def installed(self) -> bool:
        """Whether the pinned files are there to load.

        Checked before loading rather than after failing: fastembed's own
        answer to a missing file is to download it.
        """
        folder = self._folder
        return folder is not None and (folder / "model_optimized.onnx").is_file()

    async def embed(self, text: str) -> list[float]:
        """The vector for one line. Blocking work goes to a thread."""
        return await asyncio.to_thread(self._embed, text)

    def _embed(self, text: str) -> list[float]:
        vector = next(iter(self._loaded().embed([text])))
        return [float(value) for value in vector]

    def _loaded(self) -> TextEmbedding:
        if self._model is None:
            if not self.installed:
                # Not an error to hide: the caller turns this into the fallback
                # to matching words, which is what a core with no model does.
                raise ModelMissingError(
                    f"{self._model_name} is not installed; "
                    f"run scripts/fetch_models.py to download it"
                )
            try:
                refuse_if_changed(Path(str(self._folder)))
            except ModelChangedError as error:
                raise ModelMissingError(str(error)) from error
            # Imported here, not at module scope: constructing it reads a
            # 67 MB ONNX file, and most starts never touch a memory.
            from fastembed import TextEmbedding as Loaded  # noqa: PLC0415

            # `specific_model_path` is fastembed's "use these files": it skips
            # the Hugging Face download entirely, so nothing is fetched at a
            # user's first memory and nothing unverified is ever loaded.
            self._model = Loaded(
                model_name=self._model_name,
                specific_model_path=str(self._folder),
            )
            log.info("memory.embedder_loaded", model=self._model_name, folder=str(self._folder))
        return self._model
