"""Remembering something and getting it back (F15 §9).

The unit tests cover the rules one at a time. This is the path a user takes:
say "remember that ...", have it reach the tool through the rule route, see it
come back in the brain's prompt on a later turn, correct it, and take it back.

Four pieces have to agree -- the router's phrase, the plugin, the keeper and
the prompt builder -- and each of them is right on its own.

T2.17 to T2.19.
"""

from __future__ import annotations

import zlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from scout.brain.prompt import PromptInputs, build
from scout.guard import Confirmation, Guard
from scout.memory import Keeper
from scout.plugins import PluginHost, read_manifest
from scout.router import RuleRouter
from scout.sdk import Capabilities
from scout.store import Connection, apply_migrations, open_database

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"
KEY = "e" * 64


class Embedder:
    """A vector that puts lines sharing words near each other.

    `crc32`, not `hash`: Python randomises string hashing per process, so the
    same word would land in a different slot on every run and the ranking
    would change with it.
    """

    async def embed(self, text: str) -> list[float]:
        vector = [0.0] * 384
        for word in text.casefold().split():
            vector[zlib.crc32(word.encode("utf-8")) % 384] += 1.0
        return vector


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    return opened


@pytest.fixture
def wired(connection: Connection) -> dict[str, Any]:
    keeper = Keeper(connection, embedder=Embedder())
    host = PluginHost(Guard(), Capabilities(memory=keeper))
    host.load(PLUGINS / "memory")
    return {
        "keeper": keeper,
        "host": host,
        "router": RuleRouter(read_manifest(PLUGINS / "memory").rules),
    }


async def test_saying_remember_saves_it_and_the_brain_sees_it_next_turn(
    wired: dict[str, Any],
) -> None:
    """AC1 and AC3, in one go: the phrase, the row, and the prompt."""
    decision = wired["router"].route("remember that my editor is vs code")
    assert decision.route == "rule"
    assert decision.tool == "remember"

    verdict, result = await wired["host"].call("memory", "remember", decision.arguments)

    assert verdict.confirmation is Confirmation.NONE, "T0 runs"
    assert result is not None
    assert result.succeeded
    assert "my editor is vs code" in (result.message or "")

    lines = await wired["keeper"].for_prompt("which editor should i open")
    prompt = build(PromptInputs(request="open my editor", mode="assistant", memories=lines))

    assert "my editor is vs code" in prompt.messages[1].text
    assert "my editor is vs code" not in prompt.messages[0].text, "not among Scout's rules"


async def test_a_credential_is_refused_in_the_words_the_user_hears(
    wired: dict[str, Any],
) -> None:
    """§6: the refusal is the message, not a log line."""
    _, result = await wired["host"].call(
        "memory", "remember", {"content": "my password is hunter2"}
    )

    assert result is not None
    assert not result.succeeded
    assert "will not remember that" in (result.message or "")
    assert await wired["keeper"].listed() == []


async def test_forget_the_last_hour_says_how_many_went(
    connection: Connection, wired: dict[str, Any]
) -> None:
    """AC5: exactly those, and the count is spoken."""
    keeper: Keeper = wired["keeper"]
    await keeper.remember("the exam hall is block c")
    await keeper.remember("the bus leaves at eight")

    decision = wired["router"].route("forget the last hour")
    assert decision.route == "rule"
    assert decision.tool == "forget"

    _, result = await wired["host"].call("memory", "forget", decision.arguments)

    assert result is not None
    assert result.message == "Forgotten: 2 things from the last hour."
    assert await keeper.listed() == []


async def test_forgetting_an_older_memory_by_id_leaves_the_rest(
    wired: dict[str, Any],
) -> None:
    keeper: Keeper = wired["keeper"]
    going = await keeper.remember("my editor is vim")
    staying = await keeper.remember("my semester ends in may")

    _, result = await wired["host"].call("memory", "forget", {"what": going.id})

    assert result is not None
    assert result.succeeded
    assert [row.id for row in await keeper.listed()] == [staying.id]


async def test_recall_reads_back_what_is_known(wired: dict[str, Any]) -> None:
    keeper: Keeper = wired["keeper"]
    await keeper.remember("my editor is vs code")

    _, result = await wired["host"].call("memory", "recall", {"query": "editor"})

    assert result is not None
    assert "my editor is vs code" in (result.message or "")


async def test_recall_with_nothing_to_say_says_that(wired: dict[str, Any]) -> None:
    _, result = await wired["host"].call("memory", "recall", {"query": "my editor"})

    assert result is not None
    assert result.succeeded
    assert "not been asked to remember" in (result.message or "")


async def test_an_hour_old_memory_survives_forget_the_last_hour(
    connection: Connection,
) -> None:
    """The window is a window, not "everything"."""
    clock = {"now": datetime.now(UTC) - timedelta(hours=5)}
    keeper = Keeper(connection, embedder=Embedder(), clock=lambda: clock["now"])
    old = await keeper.remember("my semester ends in may")
    clock["now"] = datetime.now(UTC)
    host = PluginHost(Guard(), Capabilities(memory=keeper))
    host.load(PLUGINS / "memory")

    _, result = await host.call("memory", "forget", {})

    assert result is not None
    assert result.message == "There was nothing from the last hour to forget."
    assert [row.id for row in await keeper.listed()] == [old.id]
