"""What Scout remembers about the user (F15).

Three pieces, and the split matters: `embed.py` turns a line into a vector,
`secrets.py` decides what must never become a memory, and `keeper.py` is the
only thing that writes a row. Nothing here saves anything on its own -- every
path in starts with the user saying so (§4.2).
"""

from __future__ import annotations

from scout.memory.embed import DIMENSIONS, FOLDER, MODEL, Embedder, FastEmbedder, ModelMissingError
from scout.memory.keeper import AN_HOUR, Keeper, Kind, Proposal, Remembered
from scout.memory.secrets import LooksLikeASecretError, looks_like_a_secret

__all__ = [
    "AN_HOUR",
    "DIMENSIONS",
    "FOLDER",
    "MODEL",
    "Embedder",
    "FastEmbedder",
    "Keeper",
    "Kind",
    "LooksLikeASecretError",
    "ModelMissingError",
    "Proposal",
    "Remembered",
    "looks_like_a_secret",
]
