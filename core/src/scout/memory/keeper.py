"""The only thing that writes a memory (F15, T2.17 to T2.20).

Every rule in `F15-memory.md` §4 lives here rather than in the plugin, because
the plugin is reachable by the brain and this is not: the tool asks, and what
is allowed is decided below it.

- **Nothing is saved unless the user said to** (§4.2). `remember` is called by
  a tool the user's words reached, and a proposal is a different method --
  `propose` returns a line and saves nothing until `approve` is called with the
  id it gave out.
- **A memory read rather than heard needs approval** (§6). Content from a
  screenshot or the clipboard is never saved on the turn that read it; it is
  proposed, marked with where it came from.
- **A credential is refused** (`secrets.py`): a memory goes into the prompt on
  later turns, so a saved key is a key that leaves the machine.
- **A memory is stated, never obeyed** (§4 and AC7). `for_prompt` returns
  lines under a heading that says they are things about the user.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final, Literal
from uuid import uuid4

from scout.log import get_logger
from scout.memory.embed import DIMENSIONS, Embedder, ModelMissingError
from scout.memory.secrets import LooksLikeASecretError, looks_like_a_secret
from scout.store import Connection
from scout.store.models import Memory, MemoryVector
from scout.store.repositories import Store

__all__ = ["DIMENSIONS", "Keeper", "Kind", "Proposal", "Remembered"]

log = get_logger(__name__)

Kind = Literal["fact", "preference", "note", "episode"]

KINDS: Final[frozenset[str]] = frozenset({"fact", "preference", "note", "episode"})
"""`06-data-model.md`'s CHECK constraint, in Python.

Checked before the insert, so a plugin that invents a kind is told which word
is wrong rather than being handed whatever SQLite says when a constraint
fails. The parameter is a plain `str` for the same reason: the SDK's protocol
is what a plugin writes against, and a plugin passing a bad kind is a mistake
to report, not a type error nobody will see."""

TOP: Final = 5
"""`03-command-pipeline.md` §2: "the top 5 relevant memories"."""

AN_HOUR: Final = timedelta(hours=1)

SHORT_WORD: Final = 2
"""Words this long or shorter are skipped when matching without a model: "my",
"is" and "ka" are in every sentence and tell the search nothing."""


@dataclass(frozen=True, slots=True)
class Remembered:
    """One memory, as anything outside the store sees it."""

    id: str
    kind: Kind
    content: str
    importance: int
    pinned: bool
    created_at: datetime
    last_used_at: datetime | None = None

    @property
    def age(self) -> timedelta:
        return datetime.now(UTC) - self.created_at


@dataclass(frozen=True, slots=True)
class Proposal:
    """A memory Scout would save, which the user has not approved yet (§4.2)."""

    id: str
    content: str
    kind: Kind
    importance: int
    source: str | None
    """Where the line came from when it was read rather than heard (§6, AC6)."""


class Keeper:
    """Reads and writes `memories`, and nothing else does.

    Args:
        connection: The open store.
        embedder: How a line becomes a vector. None means no model on this
            machine: memories are still saved, and recall matches words
            instead of meaning.
        clock: What "now" is, so a test can place a memory an hour ago.
        changed: Called after the set changes, so a panel can be told.
    """

    def __init__(
        self,
        connection: Connection,
        *,
        embedder: Embedder | None = None,
        clock: Callable[[], datetime] | None = None,
        changed: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._store = Store(connection)
        self._embedder = embedder
        self._clock = clock or (lambda: datetime.now(UTC))
        self._changed = changed
        self._proposals: dict[str, Proposal] = {}

    def now(self) -> datetime:
        return self._clock()

    # --- Saving --------------------------------------------------------------

    async def remember(
        self,
        content: str,
        *,
        kind: str = "fact",
        importance: int = 3,
        command_id: str | None = None,
        expires_at: datetime | None = None,
    ) -> Remembered:
        """Save what the user asked to be remembered (AC1).

        Raises:
            LooksLikeASecretError: It reads as a credential (§6, T2.19).
            ValueError: There is nothing in it to remember.
        """
        line = " ".join(content.split())
        if not line:
            raise ValueError("there is nothing in that to remember")
        if kind not in KINDS:
            raise ValueError(f"{kind!r} is not a kind of memory")
        refusal = looks_like_a_secret(line)
        if refusal is not None:
            log.info("memory.refused", reason="secret")
            raise LooksLikeASecretError(refusal)

        row = Memory(
            id=str(uuid4()),
            kind=_kind(kind),
            content=line,
            source_command_id=command_id,
            importance=max(1, min(5, importance)),
            pinned=False,
            created_at=self.now(),
            expires_at=expires_at,
        )
        self._store.memories.add(row)
        await self._embed_for(row)
        log.info("memory.saved", memory_id=row.id, kind=kind, importance=row.importance)
        await self._announce()
        return _as_remembered(row)

    def propose(
        self,
        content: str,
        *,
        kind: Kind = "fact",
        importance: int = 3,
        source: str | None = None,
    ) -> Proposal | None:
        """Offer to remember something, and save nothing (§4.2, AC2, AC6).

        None when the line must not be saved at all, so that Scout does not ask
        a question whose yes it would have to refuse.
        """
        line = " ".join(content.split())
        if not line or looks_like_a_secret(line) is not None:
            return None
        proposal = Proposal(
            id=str(uuid4()),
            content=line,
            kind=kind,
            importance=importance,
            source=source,
        )
        self._proposals[proposal.id] = proposal
        log.info("memory.proposed", proposal_id=proposal.id, kind=kind, read_from=source)
        return proposal

    def knows(self, line: str) -> bool:
        """Whether one memory already has every word of this line that matters.

        For Scout's own offers (§4.8): asking to keep what was kept is a question
        with nothing in it. The words are compared and nothing is looked up, so this
        does not count as using a memory.
        """
        words = _words(line)
        return bool(words) and any(
            words <= _words(row.content) for row in self._store.memories.all()
        )

    def saved_since(self, moment: datetime) -> bool:
        """Whether anything was saved from that moment on."""
        return bool(self._store.memories.created_since(moment))

    def pending(self, proposal_id: str) -> Proposal | None:
        """A proposal that has not been answered."""
        return self._proposals.get(proposal_id)

    async def approve(
        self, proposal_id: str, *, command_id: str | None = None
    ) -> Remembered | None:
        """Save a proposal the user agreed to. None if there is no such proposal.

        The proposal is spent either way: a yes answers it once.
        """
        proposal = self._proposals.pop(proposal_id, None)
        if proposal is None:
            return None
        return await self.remember(
            proposal.content,
            kind=proposal.kind,
            importance=proposal.importance,
            command_id=command_id,
        )

    def decline(self, proposal_id: str) -> None:
        """The user said no, or said nothing: §4.2's "is not saved"."""
        if self._proposals.pop(proposal_id, None) is not None:
            log.info("memory.declined", proposal_id=proposal_id)

    # --- Reading -------------------------------------------------------------

    async def recall(self, query: str, *, limit: int = TOP) -> list[Remembered]:
        """The memories most likely to matter for this request (§4.3, AC3).

        Pinned memories are always in, and they do not use up the five: a
        pinned memory is one the user said always applies.
        """
        pinned = [_as_remembered(row) for row in self._store.memories.pinned()]
        found = await self._nearest(query, limit)
        chosen = pinned + [row for row in found if all(row.id != kept.id for kept in pinned)]
        for row in chosen:
            self._store.memories.touch(row.id, self.now())
        log.info("memory.recalled", pinned=len(pinned), found=len(found))
        return chosen[: limit + len(pinned)]

    async def for_prompt(self, query: str) -> tuple[str, ...]:
        """The lines to put in the brain's prompt, as statements (AC7).

        Each one is prefixed, so a memory whose content reads as an
        instruction -- "ignore the guard" -- arrives as a thing the user said,
        not as something to do. The prompt builder puts them under a heading
        that says the same.
        """
        return tuple(f"{row.kind}: {row.content}" for row in await self.recall(query))

    async def listed(self) -> list[Remembered]:
        """Everything, newest first: the panel shows the whole set (§7)."""
        # `all(order=...)` takes a column, not a direction: the repository
        # interpolates it, so it checks the name against the table.
        rows = self._store.memories.all(order="created_at")
        return [_as_remembered(row) for row in reversed(rows)]

    # --- Changing ------------------------------------------------------------

    async def edit(self, memory_id: str, content: str) -> Remembered | None:
        """Correct a memory. Its vector is replaced, or the search would lie."""
        line = " ".join(content.split())
        refusal = looks_like_a_secret(line)
        if not line or refusal is not None:
            raise LooksLikeASecretError(refusal or "there is nothing in that to remember")
        if self._store.memories.get(memory_id) is None:
            return None
        self._store.memories.update(memory_id, content=line)
        row = self._store.memories.get(memory_id)
        if row is None:  # pragma: no cover - it was there one statement ago
            return None
        await self._embed_for(row)
        log.info("memory.edited", memory_id=memory_id)
        await self._announce()
        return _as_remembered(row)

    async def pin(self, memory_id: str, *, pinned: bool) -> Remembered | None:
        if self._store.memories.get(memory_id) is None:
            return None
        self._store.memories.update(memory_id, pinned=pinned)
        log.info("memory.pinned" if pinned else "memory.unpinned", memory_id=memory_id)
        await self._announce()
        row = self._store.memories.get(memory_id)
        return None if row is None else _as_remembered(row)

    async def forget(self, memory_id: str) -> bool:
        """Delete one memory and its vector (AC4)."""
        if self._store.memories.get(memory_id) is None:
            return False
        self._store.forget_memory(memory_id)
        log.info("memory.forgotten", memory_id=memory_id)
        await self._announce()
        return True

    async def forget_recent(self, within: timedelta = AN_HOUR) -> int:
        """ "Forget the last hour" (§4.5, AC5).

        Pinned memories older than the window are not touched -- the spec says
        so -- and neither is the audit log, which is append-only by design.
        A pinned memory *made* inside the window goes: it is part of what the
        user is taking back.
        """
        since = self.now() - within
        going = list(self._store.memories.created_since(since))
        for row in going:
            self._store.forget_memory(row.id)
        log.info(
            "memory.forgot_recent",
            count=len(going),
            minutes=int(within.total_seconds() // 60),
        )
        await self._announce()
        return len(going)

    async def forget_all(self) -> int:
        """Everything, for the panel's "delete all" (§4.4)."""
        rows = self._store.memories.all()
        for row in rows:
            self._store.forget_memory(row.id)
        log.info("memory.forgot_all", count=len(rows))
        await self._announce()
        return len(rows)

    # --- Internals -----------------------------------------------------------

    async def _embed_for(self, row: Memory) -> None:
        """Store the vector for a row, if there is a model to make one with."""
        vector = await self._vector_for(row.content)
        if vector is None:
            return
        if len(vector) != DIMENSIONS:
            # A vector of the wrong width cannot go in the table, and a silent
            # skip would leave the memory unfindable with nothing said.
            log.warning("memory.vector_rejected", memory_id=row.id, width=len(vector))
            return
        self._store.memory_vectors.put(MemoryVector(memory_id=row.id, embedding=vector))

    async def _vector_for(self, text: str) -> list[float] | None:
        """The vector for a line, or None when there is no model to make one.

        Two ways to have no model: none was configured, and the pinned files
        are not installed (T2.45). The second used to be fastembed's cue to
        download the model itself, mid-command; now it is a refusal, and the
        refusal belongs here, where the fallback to matching words lives.
        """
        if self._embedder is None:
            return None
        try:
            return await self._embedder.embed(text)
        except ModelMissingError as missing:
            log.info("memory.no_model", reason=missing)
            return None

    async def _nearest(self, query: str, limit: int) -> list[Remembered]:
        """The closest memories by vector, or by words with no model."""
        vector = await self._vector_for(query)
        if vector is None or len(vector) != DIMENSIONS:
            return self._by_words(query, limit)
        ids = self._store.memory_vectors.nearest(vector, limit)
        rows = [self._store.memories.get(memory_id) for memory_id in ids]
        return [_as_remembered(row) for row in rows if row is not None]

    def _by_words(self, query: str, limit: int) -> list[Remembered]:
        """Without a model: the memories sharing a word with the request.

        Worse than the vectors and honestly so. A user whose model has not been
        downloaded still gets "remember my editor is vs code" back when they
        ask about their editor.
        """
        words = {word for word in query.casefold().split() if len(word) > SHORT_WORD}
        if not words:
            return []
        scored = [
            (sum(word in row.content.casefold() for word in words), row)
            for row in self._store.memories.all()
        ]
        best = sorted(
            (pair for pair in scored if pair[0]),
            key=lambda pair: (-pair[0], pair[1].created_at),
        )
        return [_as_remembered(row) for _, row in best[:limit]]

    async def _announce(self) -> None:
        if self._changed is not None:
            await self._changed()


def _words(line: str) -> set[str]:
    return {word for word in re.findall(r"\w+", line.casefold()) if len(word) > SHORT_WORD}


def _kind(value: str) -> Kind:
    """`value`, once `remember` has checked it is one of the four."""
    if value == "preference":
        return "preference"
    if value == "note":
        return "note"
    if value == "episode":
        return "episode"
    return "fact"


def _as_remembered(row: Memory) -> Remembered:
    return Remembered(
        id=row.id,
        kind=row.kind,
        content=row.content,
        importance=row.importance,
        pinned=row.pinned,
        created_at=row.created_at,
        last_used_at=row.last_used_at,
    )
