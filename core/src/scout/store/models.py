"""A typed model for every table in the data model (T2.1).

`06-data-model.md` §4 asks for four things SQLite will not do for us: ids are
UUID text, times are ISO 8601 UTC, booleans are 0/1 integers, and a column
ending in ``_json`` is validated with a Pydantic model on the way in *and out*.
A model per table is where all four are enforced, in one direction each:

- **Reading** (`from_row`) parses the text back into `datetime` and the JSON
  columns back into their real shapes, so a caller that got a row cannot be
  holding a string it thinks is a list.
- **Writing** (`to_columns`) turns them back, so a caller cannot write a naive
  datetime or a Python object SQLite would store as a repr.

A naive datetime is rejected rather than assumed to be UTC. Scout runs on one
laptop in one time zone, so assuming would be right nearly always, and the
retention window is exactly the place where "nearly always" deletes the wrong
rows.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime
from typing import Annotated, Any, ClassVar, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

__all__ = [
    "Action",
    "Command",
    "Feedback",
    "Memory",
    "MemoryVector",
    "Message",
    "MetricsDay",
    "Mode",
    "Plugin",
    "Profile",
    "Provider",
    "Record",
    "Session",
    "Setting",
    "Suggestion",
    "Task",
]


def _require_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("a stored time must carry a time zone; Scout writes UTC")
    return value


Utc = Annotated[datetime, AfterValidator(_require_utc)]
"""An ISO 8601 time that knows its offset. Naive values are refused."""

Uuid = Annotated[str, Field(min_length=1, max_length=64)]


class Record(BaseModel):
    """One row, as the rest of the core sees it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    TABLE: ClassVar[str]
    KEY: ClassVar[str] = "id"
    JSON_COLUMNS: ClassVar[tuple[str, ...]] = ()
    """Columns whose stored text is JSON. Named here so the two directions
    cannot disagree about which they are."""

    @classmethod
    def from_row(cls, row: Mapping[str, object]) -> Self:
        """Build a model from a `sqlite3.Row` or any mapping of columns."""
        columns: dict[str, object] = dict(row)
        for column in cls.JSON_COLUMNS:
            text = columns.get(column)
            # Only text is parsed. A caller may hand this method a mapping it
            # built itself, where the value is already the real shape; parsing
            # that again would fail on anything but a string of JSON.
            if isinstance(text, str | bytes):
                columns[column] = json.loads(text)
        return cls.model_validate(columns)

    def to_columns(self) -> dict[str, Any]:
        """The values to bind, in the types SQLite stores."""
        values = self.model_dump()
        for column in self.JSON_COLUMNS:
            value = values.get(column)
            if value is not None:
                values[column] = json.dumps(value, sort_keys=True, separators=(",", ":"))
        return {name: _as_column(value) for name, value in values.items()}

    @property
    def primary_key(self) -> object:
        """The value of this row's key column.

        Not called `key`: `Setting`'s own column is called `key`, and a field
        that shadows a property of its base class is a warning in Pydantic and
        a bug waiting in anything that reads one and means the other.
        """
        return getattr(self, self.KEY)


def _as_column(value: object) -> object:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, bool):
        return int(value)
    return value


class Profile(Record):
    """The single profile row; `CHECK (id = 1)` keeps it single."""

    TABLE: ClassVar[str] = "profile"

    id: Literal[1] = 1
    display_name: str
    language: Literal["en-IN", "hi-IN", "hinglish"] = "en-IN"
    timezone: str = "Asia/Kolkata"
    schema_version: int
    created_at: Utc


class Setting(Record):
    """One key/value setting, including the retention windows."""

    TABLE: ClassVar[str] = "settings"
    KEY: ClassVar[str] = "key"
    JSON_COLUMNS: ClassVar[tuple[str, ...]] = ("value_json",)

    key: str
    value_json: Any
    updated_at: Utc

    def to_columns(self) -> dict[str, Any]:
        """The value as JSON whatever it is: null is an answer, "keep it for good"."""
        columns = super().to_columns()
        if self.value_json is None:
            columns["value_json"] = "null"
        return columns


class Provider(Record):
    """A configured model provider. `secret_ref` names a credential; it is not one."""

    TABLE: ClassVar[str] = "providers"

    id: Uuid
    kind: Literal["gemini", "groq", "openai_compat", "anthropic", "ollama"]
    model: str
    base_url: str | None = None
    secret_ref: str | None = None
    is_default: bool = False
    daily_token_budget: int | None = None


class Mode(Record):
    """A workspace mode (F11)."""

    TABLE: ClassVar[str] = "modes"
    JSON_COLUMNS: ClassVar[tuple[str, ...]] = (
        "trigger_phrases_json",
        "steps_json",
        "allowed_tools_json",
    )

    id: Uuid
    name: str
    trigger_phrases_json: list[str]
    steps_json: list[dict[str, Any]]
    allowed_tools_json: list[str] | None = None
    created_at: Utc


class Session(Record):
    """One conversation."""

    TABLE: ClassVar[str] = "sessions"

    id: Uuid
    mode_id: Uuid | None = None
    channel: Literal["voice", "text"]
    started_at: Utc
    ended_at: Utc | None = None


class Message(Record):
    """One turn. `is_untrusted` drives the Guard's untrusted-content rule."""

    TABLE: ClassVar[str] = "messages"

    id: Uuid
    session_id: Uuid
    role: Literal["user", "assistant", "tool", "system"]
    content: str
    is_untrusted: bool = False
    tokens_in: int | None = None
    tokens_out: int | None = None
    created_at: Utc


class Command(Record):
    """One request, with the timings the latency metrics are drawn from."""

    TABLE: ClassVar[str] = "commands"

    id: Uuid
    session_id: Uuid
    transcript: str
    route: Literal["rule", "llm", "dictation", "panel"]
    intent: str | None = None
    status: Literal["ok", "failed", "cancelled", "refused"]
    stt_ms: int | None = None
    total_ms: int | None = None
    created_at: Utc


class Action(Record):
    """One tool call in the append-only audit log.

    `args_json` is whatever `mask_arguments` left: a model of this row is a
    model of what was *written down*, which is not always what the tool was
    called with. Anything that re-hashes a row must use `scout.store.records`,
    not this model, because the digest is defined over the stored text.
    """

    TABLE: ClassVar[str] = "actions"
    JSON_COLUMNS: ClassVar[tuple[str, ...]] = ("args_json", "undo_json")

    id: Uuid
    command_id: Uuid
    seq: int = Field(ge=1)
    plugin_id: str
    tool: str
    args_json: dict[str, Any]
    risk_tier: int = Field(ge=0, le=4)
    confirmation: Literal["none", "voice", "click", "typed", "denied"]
    status: Literal["ok", "failed", "refused", "undone"]
    error: str | None = None
    undo_json: dict[str, Any] | None = None
    undoes: Uuid | None = None
    prev_hash: str | None = None
    row_hash: str
    created_at: Utc


class Plugin(Record):
    """An installed plugin, its granted scopes and the checksum taken at install."""

    TABLE: ClassVar[str] = "plugins"
    JSON_COLUMNS: ClassVar[tuple[str, ...]] = (
        "manifest_json",
        "granted_permissions_json",
        "files_json",
    )

    id: str
    name: str
    version: str
    source: Literal["builtin", "local", "registry"]
    manifest_json: dict[str, Any]
    granted_permissions_json: list[str]
    enabled: bool = True
    sha256: str
    files_json: dict[str, str] = Field(default_factory=dict)
    """Each file in the folder and its digest, so a change can be named (T2.4)."""
    installed_at: Utc


class Memory(Record):
    """Something Scout was told to remember (F15)."""

    TABLE: ClassVar[str] = "memories"

    id: Uuid
    kind: Literal["fact", "preference", "note", "episode"]
    content: str
    source_command_id: Uuid | None = None
    importance: int = Field(default=3, ge=1, le=5)
    pinned: bool = False
    created_at: Utc
    last_used_at: Utc | None = None
    expires_at: Utc | None = None


class MemoryVector(Record):
    """A memory's embedding. A `vec0` virtual table, so it has no `rowid` of ours."""

    TABLE: ClassVar[str] = "memory_vectors"
    KEY: ClassVar[str] = "memory_id"

    memory_id: Uuid
    embedding: list[float]


class Task(Record):
    """A task or reminder (F14)."""

    TABLE: ClassVar[str] = "tasks"

    id: Uuid
    title: str
    notes: str | None = None
    due_at: Utc | None = None
    remind_at: Utc | None = None
    status: Literal["open", "done", "cancelled"] = "open"
    created_at: Utc
    completed_at: Utc | None = None


class Suggestion(Record):
    """At most one per command. `accepted` is null when the user said nothing."""

    TABLE: ClassVar[str] = "suggestions"

    id: Uuid
    command_id: Uuid | None = None
    text: str
    accepted: bool | None = None
    created_at: Utc


class Feedback(Record):
    """A thumb up or down on one command."""

    TABLE: ClassVar[str] = "feedback"

    id: Uuid
    command_id: Uuid
    rating: Literal[-1, 1]
    note: str | None = None
    created_at: Utc


class MetricsDay(Record):
    """One day of local counters. Nothing here is uploaded."""

    TABLE: ClassVar[str] = "metrics_daily"
    KEY: ClassVar[str] = "day"

    day: str
    commands: int
    ok: int
    avg_total_ms: int | None = None
    tokens: int | None = None
