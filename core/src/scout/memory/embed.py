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
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING, Final, Protocol, runtime_checkable

from scout.log import get_logger

if TYPE_CHECKING:  # pragma: no cover - typing only, never imported at runtime
    from fastembed import TextEmbedding

__all__ = ["DIMENSIONS", "MODEL", "Embedder", "FastEmbedder"]

log = get_logger(__name__)

MODEL: Final = "BAAI/bge-small-en-v1.5"
"""Pinned here, as `F15-memory.md` §12 asks. 384 dimensions, which is what the
`memory_vectors` table declares, and small enough to run on a CPU beside
everything else Scout is doing."""

DIMENSIONS: Final = 384


@runtime_checkable
class Embedder(Protocol):
    """Anything that can turn a line into a vector of `DIMENSIONS` floats."""

    async def embed(self, text: str) -> list[float]: ...


class FastEmbedder:
    """fastembed, loaded on first use.

    Args:
        cache_dir: Where the model files live. Scout's own `models/` folder, so
            that one directory holds everything downloaded at setup and nothing
            arrives in a user's home directory without being asked for.
        model: The model name. Changing it changes the vectors, which makes
            every stored vector meaningless -- so it is pinned, and a change
            is a migration rather than a setting.
    """

    def __init__(self, *, cache_dir: Path | None = None, model: str = MODEL) -> None:
        self._cache_dir = cache_dir
        self._model_name = model
        self._model: TextEmbedding | None = None

    async def embed(self, text: str) -> list[float]:
        """The vector for one line. Blocking work goes to a thread."""
        return await asyncio.to_thread(self._embed, text)

    def _embed(self, text: str) -> list[float]:
        vector = next(iter(self._loaded().embed([text])))
        return [float(value) for value in vector]

    def _loaded(self) -> TextEmbedding:
        if self._model is None:
            # Imported here, not at module scope: constructing it reads a
            # 130 MB ONNX file, and most starts never touch a memory.
            from fastembed import TextEmbedding as Loaded  # noqa: PLC0415

            self._model = Loaded(
                model_name=self._model_name,
                cache_dir=None if self._cache_dir is None else str(self._cache_dir),
            )
            log.info("memory.embedder_loaded", model=self._model_name)
        return self._model
