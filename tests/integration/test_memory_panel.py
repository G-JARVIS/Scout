"""The memory panel's buttons, end to end (T2.20).

`F15-memory.md` §5 names five frames and §7 the panel they are for: the user
can see everything Scout remembers, correct a line, pin one, delete one, and
forget the last hour. Until now none of the five existed, and the `memory`
plugin's own refusal pointed at a panel that was not there -- "You can still
forget it from the memory panel" was advice to open a screen nobody had built.

Forgetting goes through the plugin's tool, so a click leaves the same audit
trail as a spoken "forget that" (T2.43). Editing and pinning do not: there is
no tool for either, deliberately, because there is nothing the brain may do to
a memory except read it.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

from scout.brain import Chunk, ChunkKind, ToolRequest, Usage
from scout.bus import EventBus
from scout.config import Settings
from scout.ipc import Frame
from scout.ipc.messages import (
    MemoriesForgetRecent,
    MemoriesForgetRecentPayload,
    MemoriesListed,
    MemoriesUpdated,
    MemoriesUpdatedPayload,
    MemoryApproved,
    MemoryApprovedPayload,
    MemoryProposed,
)
from scout.main import _Session
from scout.store import Connection, apply_migrations, open_database

KEY = "a" * 64
PLUGINS = Path(__file__).resolve().parent.parent.parent / "plugins"


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    return opened


@pytest.fixture
async def session(
    connection: Connection,
    monkeypatch: pytest.MonkeyPatch,
    machine: object,
) -> Any:
    sent: list[Frame] = []

    async def collect(frame: Frame) -> None:
        sent.append(frame)

    async with EventBus() as bus:
        built = _Session(bus)
        built.build(Settings(), connection)
        assert built.host is not None
        built.host.load_all(PLUGINS)
        monkeypatch.setattr(built, "_send", collect)
        built.sent = sent  # type: ignore[attr-defined]
        yield built
        await built.close()


async def settle(session: Any) -> None:
    for _ in range(200):
        if not session._turns:
            return
        await asyncio.gather(*list(session._turns), return_exceptions=True)
    raise AssertionError("the click never finished")


def listed(session: Any) -> list[Any]:
    """The rows in the last `memories.listed` the panel was sent."""
    frames = [frame for frame in session.sent if isinstance(frame, MemoriesListed)]
    assert frames, "the panel was never sent the set"
    return list(frames[-1].payload.memories)


async def remember(session: Any, content: str) -> str:
    assert session.memory is not None
    kept = await session.memory.remember(content)
    return str(kept.id)


# --- The list ----------------------------------------------------------------


async def test_saving_a_memory_tells_the_panel(session: Any) -> None:
    """The panel never asks: it is told, like the task list (F15 §7)."""
    await remember(session, "my sister lives in Pune")
    await settle(session)

    rows = listed(session)
    assert [row.content for row in rows] == ["my sister lives in Pune"]
    assert rows[0].kind == "fact"
    assert rows[0].importance == 3
    assert rows[0].pinned is False


async def test_the_panel_is_told_the_whole_set(session: Any) -> None:
    """Not the top five: §7's panel is where the user sees everything."""
    for index in range(7):
        await remember(session, f"fact number {index}")
    await settle(session)

    assert len(listed(session)) == 7


# --- Editing and pinning ------------------------------------------------------


async def test_editing_a_memory_from_the_panel(session: Any) -> None:
    memory_id = await remember(session, "my sister lives in Pune")

    await session.handle(
        MemoriesUpdated(
            payload=MemoriesUpdatedPayload(
                memory_id=UUID(memory_id), op="edit", content="my sister lives in Nashik"
            )
        )
    )
    await settle(session)

    assert [row.content for row in listed(session)] == ["my sister lives in Nashik"]


async def test_an_edit_with_nothing_in_it_changes_nothing(session: Any) -> None:
    """The content is optional on the frame because three of the four
    operations do not take one; an edit without it is not an erase."""
    memory_id = await remember(session, "my sister lives in Pune")

    await session.handle(
        MemoriesUpdated(payload=MemoriesUpdatedPayload(memory_id=UUID(memory_id), op="edit"))
    )
    await settle(session)

    assert [row.content for row in listed(session)] == ["my sister lives in Pune"]


async def test_pinning_and_unpinning_from_the_panel(session: Any) -> None:
    memory_id = await remember(session, "I use vs code")

    await session.handle(
        MemoriesUpdated(payload=MemoriesUpdatedPayload(memory_id=UUID(memory_id), op="pin"))
    )
    await settle(session)
    assert listed(session)[0].pinned is True

    await session.handle(
        MemoriesUpdated(payload=MemoriesUpdatedPayload(memory_id=UUID(memory_id), op="unpin"))
    )
    await settle(session)
    assert listed(session)[0].pinned is False


# --- Forgetting, which goes through the Guard ---------------------------------


async def test_forgetting_one_memory_from_the_panel(session: Any, connection: Connection) -> None:
    memory_id = await remember(session, "my sister lives in Pune")

    await session.handle(
        MemoriesUpdated(payload=MemoriesUpdatedPayload(memory_id=UUID(memory_id), op="forget"))
    )
    await settle(session)

    assert listed(session) == []
    assert connection.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 0


async def test_a_forget_from_the_panel_is_in_the_audit_chain(
    session: Any, connection: Connection
) -> None:
    """T2.43's rule, applied to this panel: the click ran a tool, so there is a
    command row and an action row that belongs to it."""
    memory_id = await remember(session, "my sister lives in Pune")

    await session.handle(
        MemoriesUpdated(payload=MemoriesUpdatedPayload(memory_id=UUID(memory_id), op="forget"))
    )
    await settle(session)

    command = connection.execute("SELECT id, route, intent FROM commands").fetchone()
    assert command is not None
    assert command[1] == "panel"
    assert command[2] == "memory.forget"
    action = connection.execute(
        "SELECT command_id, plugin_id, tool, status FROM actions"
    ).fetchone()
    assert action is not None
    assert tuple(action) == (command[0], "memory", "forget", "ok")


async def test_forgetting_the_last_hour_from_the_panel(
    session: Any, connection: Connection
) -> None:
    """The button behind §4.5, and the one the `forget` tool's refusal points
    at when a page has been read in that turn."""
    await remember(session, "my sister lives in Pune")
    await remember(session, "the gas bill is due on friday")

    await session.handle(MemoriesForgetRecent(payload=MemoriesForgetRecentPayload()))
    await settle(session)

    assert listed(session) == []
    assert connection.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 0


async def test_forgetting_the_last_hour_spares_what_is_older(
    session: Any, connection: Connection
) -> None:
    """§4.5 is a window, not a reset."""
    assert session.memory is not None
    old = await session.memory.remember("my sister lives in Pune")
    connection.execute(
        "UPDATE memories SET created_at = '2020-01-01T00:00:00+00:00' WHERE id = ?",
        (old.id,),
    )

    await session.handle(MemoriesForgetRecent(payload=MemoriesForgetRecentPayload()))
    await settle(session)

    assert [row.content for row in listed(session)] == ["my sister lives in Pune"]


# --- Proposals ----------------------------------------------------------------


async def test_a_proposal_is_offered_and_saves_nothing(
    session: Any, connection: Connection
) -> None:
    proposal = await session.propose_memory("they have an exam on friday", source="screen")

    assert proposal is not None
    offered = [frame for frame in session.sent if isinstance(frame, MemoryProposed)]
    assert [frame.payload.content for frame in offered] == ["they have an exam on friday"]
    assert offered[0].payload.source == "screen", "AC6: its source is shown"
    assert connection.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 0


async def test_approving_a_proposal_saves_it(session: Any) -> None:
    proposal = await session.propose_memory("they have an exam on friday")
    assert proposal is not None

    await session.handle(
        MemoryApproved(payload=MemoryApprovedPayload(proposal_id=UUID(proposal.id), approved=True))
    )
    await settle(session)

    assert [row.content for row in listed(session)] == ["they have an exam on friday"]


async def test_declining_a_proposal_saves_nothing(session: Any, connection: Connection) -> None:
    """§4.2: "A proposal the user ignores is not saved" -- and one they refuse
    even more so."""
    proposal = await session.propose_memory("they have an exam on friday")
    assert proposal is not None

    await session.handle(
        MemoryApproved(payload=MemoryApprovedPayload(proposal_id=UUID(proposal.id), approved=False))
    )
    await settle(session)

    assert connection.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 0
    assert session.memory is not None
    assert session.memory.pending(proposal.id) is None


async def test_a_credential_is_never_proposed(session: Any) -> None:
    """Scout does not ask a question whose yes it would have to refuse."""
    assert await session.propose_memory("my password is hunter2") is None
    assert not [frame for frame in session.sent if isinstance(frame, MemoryProposed)]


async def test_approving_a_proposal_that_does_not_exist_does_nothing(session: Any) -> None:
    await session.handle(
        MemoryApproved(payload=MemoryApprovedPayload(proposal_id=uuid4(), approved=True))
    )
    await settle(session)

    assert session.memory is not None
    assert await session.memory.listed() == []


# --- What Scout offers by itself (§4.8, T3.30) ----------------------------------


class Brain:
    """Answers everything with one line, unless it is told to call a tool first."""

    name = "fake"
    accepts_images = False

    def __init__(self) -> None:
        self.first: ToolRequest | None = None

    async def stream(self, conversation: Any, tools: Any = ()) -> AsyncIterator[Chunk]:
        call, self.first = self.first, None
        if call is not None:
            yield Chunk(kind=ChunkKind.TOOL_REQUEST, tool_request=call)
        else:
            yield Chunk(kind=ChunkKind.TEXT, text="Press control and comma.")
        yield Chunk(kind=ChunkKind.DONE, usage=Usage(prompt_tokens=1, reply_tokens=1))


SAID = "I use VS Code, how do I change the font?"


@pytest.fixture
def brain(session: Any) -> Brain:
    made = Brain()
    session.pipeline._provider = made
    return made


def offered(session: Any) -> list[tuple[str, str]]:
    return [
        (frame.payload.content, frame.payload.kind)
        for frame in session.sent
        if isinstance(frame, MemoryProposed)
    ]


async def test_ac9_something_said_in_passing_is_offered_and_not_saved(
    session: Any, brain: Brain, connection: Connection
) -> None:
    await session.pipeline.typed(SAID)

    assert offered(session) == [("I use VS Code", "preference")]
    assert isinstance(session.sent[-1], MemoryProposed), "after the answer, and not before it"
    assert connection.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 0

    await session.pipeline.typed("I prefer dark colours, which theme is best?")
    assert len(offered(session)) == 1, "one question, and then a rest"


async def test_what_is_already_kept_is_not_asked_about(session: Any, brain: Brain) -> None:
    await remember(session, "they use VS Code for college")

    await session.pipeline.typed(SAID)

    assert offered(session) == []


async def test_a_turn_that_saved_a_memory_is_not_asked_about_another(
    session: Any, brain: Brain
) -> None:
    brain.first = ToolRequest("1", "memory.remember", {"content": "editor: visual studio code"})

    await session.pipeline.typed(SAID)

    assert session.memory is not None
    assert len(await session.memory.listed()) == 1
    assert offered(session) == []


async def test_no_offer_when_the_user_wants_none(
    session: Any, brain: Brain, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(session, "_settings", Settings(suggestions=False))

    await session.pipeline.typed(SAID)

    assert offered(session) == []


async def test_a_mode_that_leaves_memory_out_is_not_interrupted(session: Any, brain: Brain) -> None:
    await session.modes.start("focus")

    await session.pipeline.typed(SAID)

    assert offered(session) == []


async def test_a_command_that_failed_asks_nothing(session: Any) -> None:
    """No model is set up, so there is no answer for the question to follow."""
    await session.pipeline.typed(SAID)

    assert offered(session) == []


async def test_a_credential_said_in_passing_is_not_offered(session: Any, brain: Brain) -> None:
    await session.pipeline.typed("I use password hunter2 for college, is it good?")

    assert offered(session) == []
