"""The index of what Scout remembers gives nothing away (LLM08).

> The memory index gives away, or keeps, what the user thought was gone --
> vectors are made on this laptop, live in the same encrypted file, and go
> with their memory.

A vector is not the sentence, but it is close enough to the sentence to be
searched for it. So it has the sentence's protection and the sentence's end.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scout.memory import Keeper
from scout.store import Connection, apply_migrations, open_database

KEY = "d" * 64
MEMORY = Path(__file__).resolve().parents[2] / "core" / "src" / "scout" / "memory"


class Embedder:
    async def embed(self, text: str) -> list[float]:
        return [1.0] + [0.0] * 383


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    return opened


def vectors(connection: Connection) -> int:
    return int(connection.execute("SELECT count(*) FROM memory_vectors").fetchone()[0])


async def test_forgetting_takes_the_vector_too(connection: Connection) -> None:
    keeper = Keeper(connection, embedder=Embedder())
    remembered = await keeper.remember("my sister lives in Pune")
    assert vectors(connection) == 1

    assert await keeper.forget(remembered.id)

    assert vectors(connection) == 0
    assert await keeper.recall("where does my sister live") == []


async def test_forgetting_everything_takes_every_vector(connection: Connection) -> None:
    keeper = Keeper(connection, embedder=Embedder())
    await keeper.remember("my sister lives in Pune")
    await keeper.remember("I drink my coffee black")
    assert vectors(connection) == 2

    await keeper.forget_all()

    assert vectors(connection) == 0


def test_a_vector_is_made_without_a_network() -> None:
    """There is no client in the package, and the embedder is told which files
    to use, since left alone it would fetch its own."""
    for path in sorted(MEMORY.glob("*.py")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith(("import ", "from ")):
                assert not any(w in line for w in ("httpx", "requests", "urllib")), path.name

    assert "specific_model_path" in (MEMORY / "embed.py").read_text(encoding="utf-8")
