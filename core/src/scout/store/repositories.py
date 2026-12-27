"""One repository per table (T2.1).

Every read and write of a table goes through the object for that table, and
nothing else in the core writes SQL against the user's data. Two reasons, and
only the second is tidiness:

- **`actions` is append-only.** A rule enforced in one place is a rule; a rule
  enforced wherever somebody remembered it is a habit. `ActionRepository`
  refuses to update or delete, so the only way to write that table is to append
  through `scout.store.records`, which maintains the chain.
- Typed rows in and out. `models.py` does the conversion; this module does the
  binding, so a caller never writes a column name twice.

The facade is `Store`: one object holding one repository per table, built from
an open connection.
"""

from __future__ import annotations

import struct
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from scout.log import get_logger
from scout.store.audit_head import HEADED, forget_head
from scout.store.connection import Connection, StoreError
from scout.store.models import (
    Action,
    Command,
    Feedback,
    Memory,
    MemoryVector,
    Message,
    MetricsDay,
    Mode,
    Plugin,
    Profile,
    Provider,
    Record,
    Session,
    Setting,
    Suggestion,
    Task,
)
from scout.store.records import expire_actions

__all__ = [
    "ActionRepository",
    "AppendOnlyError",
    "CommandRepository",
    "FeedbackRepository",
    "MemoryRepository",
    "MemoryVectorRepository",
    "MessageRepository",
    "MetricsRepository",
    "ModeRepository",
    "PluginRepository",
    "ProfileRepository",
    "ProviderRepository",
    "Repository",
    "SessionRepository",
    "SettingRepository",
    "Store",
    "SuggestionRepository",
    "TaskRepository",
]

log = get_logger(__name__)


class AppendOnlyError(StoreError):
    """Something tried to change or remove an audit row."""


class Repository[RecordT: Record]:
    """Typed access to one table."""

    model: type[RecordT]

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    @property
    def connection(self) -> Connection:
        return self._connection

    # --- reading ------------------------------------------------------------

    def get(self, key: object) -> RecordT | None:
        row = self._connection.execute(
            f"SELECT * FROM {self.model.TABLE} WHERE {self.model.KEY} = ?", (key,)
        ).fetchone()
        return None if row is None else self.model.from_row(row)

    def all(self, *, limit: int | None = None, order: str | None = None) -> list[RecordT]:
        """Every row, newest last unless `order` says otherwise.

        Args:
            limit: At most this many rows.
            order: A column name to order by. Only a column of this table is
                accepted, because it is interpolated rather than bound.
        """
        clause = ""
        if order is not None:
            clause = f" ORDER BY {self._column(order)}"
        sql = f"SELECT * FROM {self.model.TABLE}{clause}"
        if limit is not None:
            sql += " LIMIT ?"
            rows = self._connection.execute(sql, (limit,)).fetchall()
        else:
            rows = self._connection.execute(sql).fetchall()
        return [self.model.from_row(row) for row in rows]

    def count(self) -> int:
        row = self._connection.execute(f"SELECT count(*) FROM {self.model.TABLE}").fetchone()
        return int(row[0])

    def where(self, clause: str, parameters: Sequence[object] = ()) -> list[RecordT]:
        """Rows matching a WHERE clause written by this module's own code.

        The clause is interpolated, so it never carries a user value: those go
        in `parameters`. Nothing outside the store package calls this.
        """
        rows = self._connection.execute(
            f"SELECT * FROM {self.model.TABLE} WHERE {clause}", tuple(parameters)
        ).fetchall()
        return [self.model.from_row(row) for row in rows]

    # --- writing ------------------------------------------------------------

    def add(self, record: RecordT) -> RecordT:
        columns = record.to_columns()
        names = ", ".join(columns)
        marks = ", ".join("?" for _ in columns)
        self._connection.execute(
            f"INSERT INTO {self.model.TABLE} ({names}) VALUES ({marks})",
            tuple(columns.values()),
        )
        return record

    def put(self, record: RecordT) -> RecordT:
        """Insert, or replace the row with the same key."""
        columns = record.to_columns()
        names = ", ".join(columns)
        marks = ", ".join("?" for _ in columns)
        self._connection.execute(
            f"INSERT OR REPLACE INTO {self.model.TABLE} ({names}) VALUES ({marks})",
            tuple(columns.values()),
        )
        return record

    def update(self, key: object, **changes: object) -> None:
        """Change named columns of one row.

        Values are converted the way `to_columns` converts them, so a caller
        may pass a `datetime` or a `bool` and get ISO text or 0/1.
        """
        if not changes:
            return
        assignments = ", ".join(f"{self._column(name)} = ?" for name in changes)
        values = [_as_column(value) for value in changes.values()]
        self._connection.execute(
            f"UPDATE {self.model.TABLE} SET {assignments} WHERE {self.model.KEY} = ?",
            (*values, key),
        )

    def delete(self, key: object) -> int:
        cursor = self._connection.execute(
            f"DELETE FROM {self.model.TABLE} WHERE {self.model.KEY} = ?", (key,)
        )
        return int(cursor.rowcount)

    def delete_where(self, clause: str, parameters: Sequence[object] = ()) -> int:
        cursor = self._connection.execute(
            f"DELETE FROM {self.model.TABLE} WHERE {clause}", tuple(parameters)
        )
        return int(cursor.rowcount)

    def delete_all(self) -> int:
        cursor = self._connection.execute(f"DELETE FROM {self.model.TABLE}")
        return int(cursor.rowcount)

    # --- internals ----------------------------------------------------------

    def _column(self, name: str) -> str:
        """Check a column name before interpolating it."""
        if name not in self.model.model_fields:
            raise StoreError(f"{self.model.TABLE} has no column {name!r}")
        return name


def _as_column(value: object) -> object:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, bool):
        return int(value)
    return value


class ProfileRepository(Repository[Profile]):
    model = Profile

    def current(self) -> Profile | None:
        return self.get(1)


class SettingRepository(Repository[Setting]):
    model = Setting

    def value(self, key: str, default: object = None) -> object:
        """The stored value, already parsed from its JSON."""
        setting = self.get(key)
        return default if setting is None else setting.value_json

    def set_value(self, key: str, value: object) -> Setting:
        return self.put(Setting(key=key, value_json=value, updated_at=datetime.now(UTC)))


class ProviderRepository(Repository[Provider]):
    model = Provider

    def default(self) -> Provider | None:
        rows = self.where("is_default = 1 LIMIT 1")
        return rows[0] if rows else None

    def of_kind(self, kind: str) -> Provider | None:
        return next((row for row in self.all() if row.kind == kind), None)


class ModeRepository(Repository[Mode]):
    model = Mode

    def by_name(self, name: str) -> Mode | None:
        rows = self.where("name = ?", (name,))
        return rows[0] if rows else None


class SessionRepository(Repository[Session]):
    model = Session


class MessageRepository(Repository[Message]):
    model = Message

    def for_session(self, session_id: str) -> list[Message]:
        return self.where("session_id = ? ORDER BY created_at", (session_id,))


class CommandRepository(Repository[Command]):
    model = Command

    def for_session(self, session_id: str) -> list[Command]:
        return self.where("session_id = ? ORDER BY created_at", (session_id,))


class ActionRepository(Repository[Action]):
    """The audit log. Readable here, writable only through `records.py`.

    `06-data-model.md` calls the table append-only and allows one exception: a
    row may be updated to record `undone`. Scout does not take that exception.
    `row_hash` covers `status`, so changing it in place would break the chain
    at that row and make the log unverifiable — which is the opposite of what
    the audit log is for. An undo is recorded by appending the undoing call,
    exactly as ADR 0009 describes.
    """

    model = Action

    def for_command(self, command_id: str) -> list[Action]:
        return self.where("command_id = ? ORDER BY seq", (command_id,))

    def add(self, record: Action) -> Action:
        raise AppendOnlyError(
            f"append action {record.id} through scout.store.records.record_action, "
            "which maintains the chain"
        )

    def put(self, record: Action) -> Action:
        raise AppendOnlyError(f"the audit log is append-only; {record.id} cannot be replaced")

    def update(self, key: object, **changes: object) -> None:
        raise AppendOnlyError(
            "the audit log is append-only; record a new action instead of setting "
            f"{sorted(changes)} on {key!r}"
        )

    def delete(self, key: object) -> int:
        raise AppendOnlyError(
            f"the audit log is append-only; {key!r} ages out under retention only"
        )

    def delete_where(self, clause: str, parameters: Sequence[object] = ()) -> int:
        raise AppendOnlyError(
            f"the audit log is append-only; rows matching {clause!r} "
            f"({len(parameters)} parameter(s)) age out under retention only"
        )

    def delete_all(self) -> int:
        raise AppendOnlyError("the audit log is append-only; use the erase-everything path")

    def expire(self, older_than: datetime) -> int:
        """Remove rows past the retention window.

        The one deletion the table allows, and the reason it is a method of its
        own: retention is a policy with a date, not a caller with a WHERE
        clause. `06-data-model.md` §2 sets the window at 180 days.
        """
        return expire_actions(self._connection, older_than)

    def erase_everything(self) -> int:
        """Remove every row, for "delete everything" only.

        The user may delete their own audit log; nothing else may.
        """
        cursor = self._connection.execute("DELETE FROM actions")
        self._connection.execute("DELETE FROM settings WHERE key = ?", (HEADED,))
        forget_head()
        return int(cursor.rowcount)


class PluginRepository(Repository[Plugin]):
    model = Plugin

    def enabled(self) -> list[Plugin]:
        return self.where("enabled = 1 ORDER BY name")


class MemoryRepository(Repository[Memory]):
    model = Memory

    def pinned(self) -> list[Memory]:
        return self.where("pinned = 1 ORDER BY created_at")

    def created_since(self, since: datetime) -> list[Memory]:
        return self.where("created_at >= ? ORDER BY created_at", (since.isoformat(),))

    def expired(self, now: datetime) -> list[Memory]:
        return self.where("expires_at IS NOT NULL AND expires_at < ?", (now.isoformat(),))

    def touch(self, memory_id: str, when: datetime | None = None) -> None:
        """Record that a memory was used, which is what expiry is measured from."""
        self.update(memory_id, last_used_at=when or datetime.now(UTC))


class MemoryVectorRepository(Repository[MemoryVector]):
    """`memory_vectors` is a `vec0` virtual table, so it is handled by hand.

    It has no `ON DELETE` link to `memories` — an open question in
    `06-data-model.md` that is answered here: `MemoryRepository` has no delete
    of its own, and `Store.forget_memory` removes both rows together. A vector
    left behind would keep a deleted memory findable.
    """

    model = MemoryVector

    def add(self, record: MemoryVector) -> MemoryVector:
        self._connection.execute(
            "INSERT INTO memory_vectors (memory_id, embedding) VALUES (?, vec_f32(?))",
            (record.memory_id, _vector_json(record.embedding)),
        )
        return record

    def put(self, record: MemoryVector) -> MemoryVector:
        self.delete(record.memory_id)
        return self.add(record)

    def nearest(self, embedding: list[float], limit: int = 5) -> list[str]:
        """The ids closest to this vector, nearest first (F15 §4.3, T2.18).

        A `vec0` MATCH with a LIMIT, which is what sqlite-vec is for: the
        alternative is reading every vector into Python and sorting there,
        which is the same answer a thousand times more slowly.
        """
        rows = self._connection.execute(
            "SELECT memory_id FROM memory_vectors "
            "WHERE embedding MATCH vec_f32(?) AND k = ? ORDER BY distance",
            (_vector_json(embedding), limit),
        ).fetchall()
        return [str(row[0]) for row in rows]

    def get(self, key: object) -> MemoryVector | None:
        row = self._connection.execute(
            "SELECT memory_id, embedding FROM memory_vectors WHERE memory_id = ?", (key,)
        ).fetchone()
        if row is None:
            return None
        return MemoryVector(memory_id=str(row[0]), embedding=_vector_floats(row[1]))


def _vector_json(embedding: Iterable[float]) -> str:
    return "[" + ",".join(repr(float(value)) for value in embedding) + "]"


def _vector_floats(blob: bytes | memoryview) -> list[float]:
    raw = bytes(blob)
    return list(struct.unpack(f"<{len(raw) // 4}f", raw))


class TaskRepository(Repository[Task]):
    model = Task

    def open_tasks(self) -> list[Task]:
        return self.where("status = 'open' ORDER BY remind_at IS NULL, remind_at")

    def due(self, before: datetime) -> list[Task]:
        return self.where(
            "status = 'open' AND remind_at IS NOT NULL AND remind_at <= ? ORDER BY remind_at",
            (before.isoformat(),),
        )


class SuggestionRepository(Repository[Suggestion]):
    model = Suggestion

    def since(self, moment: datetime) -> list[Suggestion]:
        """The offers made from this moment on."""
        return self.where("created_at >= ?", (moment.isoformat(),))


class FeedbackRepository(Repository[Feedback]):
    model = Feedback


class MetricsRepository(Repository[MetricsDay]):
    model = MetricsDay

    def tokens_on(self, day: str) -> int:
        """Tokens the model has cost on one day, `YYYY-MM-DD`."""
        row = self.get(day)
        return 0 if row is None else row.tokens or 0

    def add_tokens(self, day: str, tokens: int) -> None:
        """Add to a day's tokens, leaving its other counters as they are."""
        self._connection.execute(
            f"INSERT INTO {self.model.TABLE} (day, commands, ok, tokens) VALUES (?, 0, 0, ?) "
            "ON CONFLICT (day) DO UPDATE SET tokens = coalesce(tokens, 0) + excluded.tokens",
            (day, tokens),
        )

    def since(self, day: str) -> list[MetricsDay]:
        """The days from this one on, oldest first."""
        return self.where("day >= ? ORDER BY day", (day,))

    def expire(self, before_day: str) -> int:
        """Remove days older than the window. `06-data-model.md` §2: one year."""
        return self.delete_where("day < ?", (before_day,))


@dataclass(slots=True)
class Store:
    """Every repository, over one connection."""

    connection: Connection

    @property
    def profile(self) -> ProfileRepository:
        return ProfileRepository(self.connection)

    @property
    def settings(self) -> SettingRepository:
        return SettingRepository(self.connection)

    @property
    def providers(self) -> ProviderRepository:
        return ProviderRepository(self.connection)

    @property
    def modes(self) -> ModeRepository:
        return ModeRepository(self.connection)

    @property
    def sessions(self) -> SessionRepository:
        return SessionRepository(self.connection)

    @property
    def messages(self) -> MessageRepository:
        return MessageRepository(self.connection)

    @property
    def commands(self) -> CommandRepository:
        return CommandRepository(self.connection)

    @property
    def actions(self) -> ActionRepository:
        return ActionRepository(self.connection)

    @property
    def plugins(self) -> PluginRepository:
        return PluginRepository(self.connection)

    @property
    def memories(self) -> MemoryRepository:
        return MemoryRepository(self.connection)

    @property
    def memory_vectors(self) -> MemoryVectorRepository:
        return MemoryVectorRepository(self.connection)

    @property
    def tasks(self) -> TaskRepository:
        return TaskRepository(self.connection)

    @property
    def suggestions(self) -> SuggestionRepository:
        return SuggestionRepository(self.connection)

    @property
    def feedback(self) -> FeedbackRepository:
        return FeedbackRepository(self.connection)

    @property
    def metrics(self) -> MetricsRepository:
        return MetricsRepository(self.connection)

    def forget_memory(self, memory_id: str) -> None:
        """Delete a memory and its vector, which no foreign key does for us."""
        self.memory_vectors.delete(memory_id)
        self.memories.delete(memory_id)
