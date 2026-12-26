"""The real embedding model, when it is on the machine (T2.45).

Skipped when the files are not there, like the other model tests: CI has no
models, and a test that silently passed because a 67 MB file was missing would
be worse than one that says it did not run.

What this file is for is the thing the unit tests cannot assert: that the five
files `models.toml` pins are the five files fastembed needs, and that it loads
them from that folder rather than reaching for Hugging Face.
"""

from __future__ import annotations

import socket

import pytest

from scout.config import app_paths
from scout.memory import DIMENSIONS, FOLDER, FastEmbedder

FOLDER_PATH = app_paths().models_dir / FOLDER

pytestmark = pytest.mark.skipif(
    not (FOLDER_PATH / "model_optimized.onnx").is_file(),
    reason="no embedding model; run scripts/fetch_models.py",
)


async def test_the_pinned_files_are_enough_to_embed() -> None:
    """The real check on the pin: the weights, the tokenizer and its two
    configuration files, and nothing else."""
    vector = await FastEmbedder(folder=FOLDER_PATH).embed("my sister lives in Pune")

    assert len(vector) == DIMENSIONS
    assert any(value != 0.0 for value in vector)


async def test_a_question_lands_near_its_answer() -> None:
    """Recall is about meaning, so the arithmetic has to actually work: a
    question and the fact that answers it must come out close together."""
    embedder = FastEmbedder(folder=FOLDER_PATH)

    fact = await embedder.embed("my sister lives in Pune")
    question = await embedder.embed("where does my sister live")
    unrelated = await embedder.embed("the Wi-Fi password is on the router")

    def closeness(left: list[float], right: list[float]) -> float:
        return sum(a * b for a, b in zip(left, right, strict=True))

    assert closeness(fact, question) > closeness(fact, unrelated)


async def test_nothing_is_downloaded_while_the_model_loads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The point of T2.45. Before it, fastembed fetched the model itself at
    first use; here the socket is taken away, and the load still works.
    """

    def no_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("the embedder tried to reach the network")

    monkeypatch.setattr(socket, "create_connection", no_network)
    monkeypatch.setattr(socket.socket, "connect", no_network)

    vector = await FastEmbedder(folder=FOLDER_PATH).embed("remember the gas bill")

    assert len(vector) == DIMENSIONS
