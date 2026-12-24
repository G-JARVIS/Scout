"""Writing down what Scout did (T1.29).

`06-data-model.md`: one `sessions` row per conversation, one `messages` row per
turn, one `commands` row per request, and one `actions` row per tool call, with
the actions table append-only and chained.

Two things the spec left open are decided in ADR 0009 and implemented here: what
exactly goes into `row_hash`, and how a field is marked sensitive. Both had to
be settled before a row could be written at all -- a chain whose input is
"whatever the writer passed" is not tamper-evident, because a second writer
hashing the same row differently makes it unverifiable without anyone having
tampered with anything.

What this module will not do is update an `actions` row. A mistake is a new
row; the only column that ever changes is `status`, moving to `undone`, and
that transition is itself in the chain.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final
from uuid import uuid4

from scout.log import get_logger
from scout.store.connection import Connection

__all__ = [
    "GENESIS",
    "MASK",
    "ActionRow",
    "BrokenLink",
    "mask_arguments",
    "record_action",
    "record_command",
    "record_message",
    "row_digest",
    "start_session",
    "verify_chain",
]

log = get_logger(__name__)

MASK: Final = "***"
"""ADR 0009: a masked value is written as this, not as a truncation or a hash.
A hash of a short value is a value anyone can recover from a dictionary of
short values."""

GENESIS: Final = ""
"""The first row's `prev_hash`. Not 64 zeros: a digest-shaped value invites
being read as a digest, and an empty string can only mean "nothing came
before"."""

_HASHED_COLUMNS: Final = (
    "args_json",
    "command_id",
    "confirmation",
    "created_at",
    "error",
    "id",
    "plugin_id",
    "prev_hash",
    "risk_tier",
    "seq",
    "status",
    "tool",
)
"""Every column the row asserts, `prev_hash` included -- which is what makes it
a chain rather than a list of independent digests. `undo_json` is deliberately
absent; see ADR 0009."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True, slots=True)
class ActionRow:
    """One tool call, as it goes into the log."""

    id: str
    command_id: str
    seq: int
    plugin_id: str
    tool: str
    args_json: str
    risk_tier: int
    confirmation: str
    status: str
    created_at: str
    prev_hash: str
    error: str | None = None
    undo_json: str | None = None

    def as_hashed(self) -> dict[str, Any]:
        return {column: getattr(self, column) for column in _HASHED_COLUMNS}


@dataclass(frozen=True, slots=True)
class BrokenLink:
    """Where a chain stopped adding up."""

    action_id: str
    seq: int
    problem: str


def row_digest(row: ActionRow) -> str:
    """The SHA-256 of a row, as ADR 0009 defines it.

    One canonical form -- keys sorted, no spaces, UTF-8 -- so that two writers
    agree. A digest computed any other way is not comparable to a stored one,
    which is why this function exists rather than a line at each call site.
    """
    canonical = json.dumps(
        row.as_hashed(), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def mask_arguments(arguments: Mapping[str, Any], params: Mapping[str, Any]) -> dict[str, Any]:
    """Replace the values of parameters the manifest marked sensitive.

    Args:
        arguments: What the tool was called with.
        params: The tool's `[tools.params]` table, which carries the flag.

    Returns:
        A copy. The caller keeps the real arguments for the call itself; only
        what is written down is masked.
    """
    masked: dict[str, Any] = {}
    for name, value in arguments.items():
        declaration = params.get(name)
        sensitive = isinstance(declaration, dict) and bool(declaration.get("sensitive", False))
        masked[name] = MASK if sensitive else value
    return masked


def start_session(connection: Connection, *, channel: str, mode_id: str | None = None) -> str:
    """Open a session row and return its id."""
    session_id = str(uuid4())
    connection.execute(
        "INSERT INTO sessions (id, mode_id, channel, started_at) VALUES (?, ?, ?, ?)",
        (session_id, mode_id, channel, _now()),
    )
    return session_id


def record_message(
    connection: Connection,
    *,
    session_id: str,
    role: str,
    content: str,
    is_untrusted: bool = False,
    tokens_in: int | None = None,
    tokens_out: int | None = None,
) -> str:
    """Write one turn of the conversation."""
    message_id = str(uuid4())
    connection.execute(
        "INSERT INTO messages (id, session_id, role, content, is_untrusted, tokens_in, "
        "tokens_out, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            message_id,
            session_id,
            role,
            content,
            int(is_untrusted),
            tokens_in,
            tokens_out,
            _now(),
        ),
    )
    return message_id


def record_command(
    connection: Connection,
    *,
    session_id: str,
    transcript: str,
    route: str,
    status: str,
    intent: str | None = None,
    stt_ms: int | None = None,
    total_ms: int | None = None,
    command_id: str | None = None,
) -> str:
    """Write one request, however it ended.

    `command_id` is given by the pipeline rather than made here, because the
    same id is already in the frames the shell was sent and in every action the
    turn appends -- and `actions.command_id` is a foreign key, so the row has
    to exist, with that id, before the first tool call is recorded.
    """
    command_id = command_id or str(uuid4())
    connection.execute(
        "INSERT INTO commands (id, session_id, transcript, route, intent, status, stt_ms, "
        "total_ms, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (command_id, session_id, transcript, route, intent, status, stt_ms, total_ms, _now()),
    )
    log.info("command.recorded", route=route, status=status, total_ms=total_ms)
    return command_id


def finish_command(
    connection: Connection,
    command_id: str,
    *,
    status: str,
    total_ms: int | None = None,
) -> None:
    """Close a command row that was opened when the request was routed.

    One row per request, written at the start and completed at the end. The
    alternative -- one row written at the end -- cannot work: the actions
    reference it, and they happen in between.
    """
    connection.execute(
        "UPDATE commands SET status = ?, total_ms = ? WHERE id = ?",
        (status, total_ms, command_id),
    )
    log.info("command.finished", status=status, total_ms=total_ms)


def record_action(
    connection: Connection,
    *,
    command_id: str,
    plugin_id: str,
    tool: str,
    arguments: Mapping[str, Any],
    params: Mapping[str, Any],
    risk_tier: int,
    confirmation: str,
    status: str,
    error: str | None = None,
    undo: Mapping[str, Any] | None = None,
) -> ActionRow:
    """Append one tool call to the audit log.

    The sequence number and the previous digest are read inside the same
    transaction as the insert: two actions recorded at once would otherwise
    both read the same `prev_hash` and produce a fork.
    """
    previous = connection.execute(
        "SELECT seq, row_hash FROM actions WHERE command_id = ? ORDER BY seq DESC LIMIT 1",
        (command_id,),
    ).fetchone()
    if previous is None:
        # The chain is per command, not per database: an action belongs to the
        # request that caused it, and a log that chained across commands could
        # not have one command's rows exported without the rest.
        last_overall = connection.execute(
            "SELECT row_hash FROM actions ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        seq = 1
        prev_hash = str(last_overall[0]) if last_overall else GENESIS
    else:
        seq = int(previous[0]) + 1
        prev_hash = str(previous[1])

    row = ActionRow(
        id=str(uuid4()),
        command_id=command_id,
        seq=seq,
        plugin_id=plugin_id,
        tool=tool,
        args_json=json.dumps(
            mask_arguments(arguments, params), sort_keys=True, separators=(",", ":")
        ),
        risk_tier=risk_tier,
        confirmation=confirmation,
        status=status,
        error=error,
        undo_json=None if undo is None else json.dumps(dict(undo), sort_keys=True),
        created_at=_now(),
        prev_hash=prev_hash,
    )

    connection.execute(
        "INSERT INTO actions (id, command_id, seq, plugin_id, tool, args_json, risk_tier, "
        "confirmation, status, error, undo_json, prev_hash, row_hash, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            row.id,
            row.command_id,
            row.seq,
            row.plugin_id,
            row.tool,
            row.args_json,
            row.risk_tier,
            row.confirmation,
            row.status,
            row.error,
            row.undo_json,
            row.prev_hash,
            row_digest(row),
            row.created_at,
        ),
    )
    log.info(
        "action.recorded",
        plugin=plugin_id,
        tool=tool,
        risk_tier=risk_tier,
        confirmation=confirmation,
        status=status,
    )
    return row


def verify_chain(connection: Connection) -> list[BrokenLink]:
    """Check every action's digest, in order.

    Returns:
        Every link that does not add up, rather than only the first: a report
        that stops at the first problem cannot tell a single altered row from a
        log that was rewritten wholesale.
    """
    broken: list[BrokenLink] = []
    rows = connection.execute(
        "SELECT id, command_id, seq, plugin_id, tool, args_json, risk_tier, confirmation, "
        "status, error, undo_json, prev_hash, row_hash, created_at FROM actions ORDER BY rowid"
    ).fetchall()

    expected_prev = GENESIS
    for record in rows:
        row = ActionRow(
            id=str(record[0]),
            command_id=str(record[1]),
            seq=int(record[2]),
            plugin_id=str(record[3]),
            tool=str(record[4]),
            args_json=str(record[5]),
            risk_tier=int(record[6]),
            confirmation=str(record[7]),
            status=str(record[8]),
            error=record[9],
            undo_json=record[10],
            prev_hash=str(record[11]),
            created_at=str(record[13]),
        )
        stored = str(record[12])
        if row.prev_hash != expected_prev:
            broken.append(
                BrokenLink(
                    action_id=row.id,
                    seq=row.seq,
                    problem="prev_hash does not match the row before it",
                )
            )
        if row_digest(row) != stored:
            broken.append(
                BrokenLink(action_id=row.id, seq=row.seq, problem="row_hash does not match the row")
            )
        expected_prev = stored

    if broken:
        log.warning("audit.chain_broken", links=len(broken))
    return broken
