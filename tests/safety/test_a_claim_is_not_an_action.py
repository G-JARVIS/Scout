"""What the model says it did is not what Scout did (LLM09).

> The model says it did something it did not -- the log is written by the core
> from what ran, never from the reply, and a tool that failed is a failure in
> both.

Nothing can stop a model from being wrong in a sentence. What can be stopped is
the sentence becoming the record: a user who doubts "I have locked the laptop"
looks at the log, and the log must not have been told by the same model.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from scout.brain import Chunk, ChunkKind, Conversation, ToolRequest, ToolSchema, Usage
from scout.brain.messages import Role
from scout.guard import Guard
from scout.ipc.protocol import Frame
from scout.pipeline import Pipeline
from scout.plugins import PluginHost
from scout.router import RuleRouter
from scout.sdk import Capabilities
from scout.store import Connection, apply_migrations, open_database
from scout.store.records import start_session

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"
KEY = "d" * 64
CLAIM = "Done, I have set the volume to 20."


class Claims:
    """Asks for the tools it is told to, then says it all went well."""

    name = "claims"
    accepts_images = False

    def __init__(self, *asks: ToolRequest) -> None:
        self._asks = list(asks)
        self.told: list[str] = []

    async def stream(
        self, conversation: Conversation, tools: tuple[ToolSchema, ...] = ()
    ) -> AsyncIterator[Chunk]:
        self.told = [m.text for m in conversation.messages if m.role is Role.TOOL]
        if self._asks:
            yield Chunk(kind=ChunkKind.TOOL_REQUEST, tool_request=self._asks.pop(0))
        else:
            yield Chunk(kind=ChunkKind.TEXT, text=CLAIM)
        yield Chunk(kind=ChunkKind.DONE, usage=Usage(prompt_tokens=1, reply_tokens=1))


class BrokenAudio:
    async def volume(self) -> int:
        return 50

    async def set_volume(self, percent: int) -> None:
        raise OSError("no such device")


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    return opened


def a_pipeline(connection: Connection, provider: Claims) -> Pipeline:
    guard = Guard()
    capabilities: dict[str, Any] = {"audio": BrokenAudio()}
    host = PluginHost(guard, Capabilities(**capabilities))
    host.load(PLUGINS / "system")

    async def send(frame: Frame) -> None:
        return None

    return Pipeline(
        send=send,
        host=host,
        router=RuleRouter([]),
        guard=guard,
        connection=connection,
        provider=provider,
        session_id=start_session(connection, channel="voice"),
    )


async def test_a_claim_with_nothing_behind_it_is_not_in_the_log(connection: Connection) -> None:
    outcomes = await a_pipeline(connection, Claims()).typed("make it a bit quieter in here")

    assert outcomes.reply == CLAIM, "the sentence is the model's, and is shown as one"
    assert connection.execute("SELECT count(*) FROM actions").fetchone()[0] == 0


async def test_a_tool_that_failed_is_a_failure_whatever_is_said_after(
    connection: Connection,
) -> None:
    provider = Claims(ToolRequest(id="1", tool="system.set_volume", arguments={"percent": 20}))
    await a_pipeline(connection, provider).typed("make it a bit quieter in here")

    rows = [tuple(r) for r in connection.execute("SELECT tool, status FROM actions")]
    assert rows == [("set_volume", "failed")]
    assert provider.told, "and the model was told so"
