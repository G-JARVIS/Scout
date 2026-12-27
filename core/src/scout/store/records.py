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
row, and so is an undo, which names the row it took back (ADR 0013).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final
from uuid import uuid4

from scout.config.secrets import SecretStoreError
from scout.log import get_logger
from scout.store.audit_head import HEADED, Cut, Head, read_head, write_head
from scout.store.connection import Connection

__all__ = [
    "GENESIS",
    "MASK",
    "ActionRow",
    "BrokenLink",
    "expire_actions",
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
absent; see ADR 0009. `undoes` is added by `as_hashed`, on the rows that have
it (ADR 0013)."""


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
    undoes: str | None = None

    def as_hashed(self) -> dict[str, Any]:
        hashed = {column: getattr(self, column) for column in _HASHED_COLUMNS}
        if self.undoes is not None:
            # Only when it is set, so that a row written before the column
            # existed keeps the digest it was given.
            hashed["undoes"] = self.undoes
        return hashed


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
    undoes: str | None = None,
    action_id: str | None = None,
) -> ActionRow:
    """Append one tool call to the audit log.

    `action_id` is given by the pipeline, which told the shell about the call
    before it ran, and `undoes` names the action this one took back (ADR 0013).

    Each row follows the last one written, whichever command that belonged to;
    `seq` numbers it within its own. What it follows is read from the head
    (ADR 0012) and not from the table, so that a log somebody shortened keeps a
    gap where the missing rows were.
    """
    head = _current_head(connection)
    if head is None:
        newest = connection.execute(
            "SELECT row_hash FROM actions ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        prev_hash = GENESIS if newest is None else str(newest[0])
    else:
        prev_hash = head.last
    seq = int(
        connection.execute(
            "SELECT coalesce(max(seq), 0) + 1 FROM actions WHERE command_id = ?", (command_id,)
        ).fetchone()[0]
    )

    row = ActionRow(
        id=action_id or str(uuid4()),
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
        undoes=undoes,
        created_at=_now(),
        prev_hash=prev_hash,
    )
    digest = row_digest(row)

    connection.execute(
        "INSERT INTO actions (id, command_id, seq, plugin_id, tool, args_json, risk_tier, "
        "confirmation, status, error, undo_json, undoes, prev_hash, row_hash, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
            row.undoes,
            row.prev_hash,
            digest,
            row.created_at,
        ),
    )
    if head is not None:
        _keep_head(head.model_copy(update={"count": head.count + 1, "last": digest}))
    log.info(
        "action.recorded",
        plugin=plugin_id,
        tool=tool,
        risk_tier=risk_tier,
        confirmation=confirmation,
        status=status,
    )
    return row


def expire_actions(connection: Connection, older_than: datetime) -> int:
    """Remove the oldest rows, up to the first that is inside the window.

    From the front and nowhere else, whatever the clock said when a row was
    written: rows taken out of the middle are what tampering looks like. The
    head is told first, so that stopping half way is not mistaken for it.
    """
    boundary = connection.execute(
        "SELECT coalesce(min(rowid), 9223372036854775807) FROM actions WHERE created_at >= ?",
        (older_than.isoformat(),),
    ).fetchone()[0]
    old = connection.execute(
        "SELECT row_hash FROM actions WHERE rowid < ? ORDER BY rowid DESC", (boundary,)
    ).fetchall()
    if not old:
        return 0

    head = _current_head(connection)
    if head is not None:
        cut = Cut(after=str(old[0][0]), count=head.count - len(old))
        head = head.model_copy(update={"pending": cut})
        _keep_head(head)
    cursor = connection.execute("DELETE FROM actions WHERE rowid < ?", (boundary,))
    if head is not None:
        _keep_head(head.settled(_first_prev(connection)))
    return int(cursor.rowcount)


def _first_prev(connection: Connection) -> str | None:
    row = connection.execute("SELECT prev_hash FROM actions ORDER BY rowid LIMIT 1").fetchone()
    return None if row is None else str(row[0])


def _current_head(connection: Connection) -> Head | None:
    """The head to write after, brought up to date with a write that was cut short.

    Never brought up to date with anything else: a log that does not end where
    the head says is one for `verify_chain` to report, and it stays that way.

    Returns:
        None when Credential Manager cannot be reached. The action is recorded
        all the same: a log with an unsure end is better than a gap in it.
    """
    try:
        head = read_head()
    except SecretStoreError as error:
        log.warning("audit.head_unavailable", problem=error)
        return None

    first_prev = _first_prev(connection)
    newest = connection.execute(
        "SELECT prev_hash, row_hash FROM actions ORDER BY rowid DESC LIMIT 1"
    ).fetchone()
    if head is None:
        # The first action ever, a log from before there was a head, or one
        # whose head has been taken away -- and only the last leaves a mark.
        head = Head(
            count=int(connection.execute("SELECT count(*) FROM actions").fetchone()[0]),
            last=GENESIS if newest is None else str(newest[1]),
            cut=first_prev or GENESIS,
            lost=_was_headed(connection),
        )
        _keep_head(head)
        connection.execute(
            "INSERT OR REPLACE INTO settings (key, value_json, updated_at) VALUES (?, 'true', ?)",
            (HEADED, _now()),
        )
        return head

    head = head.settled(first_prev)
    if newest is not None and str(newest[0]) == head.last:
        head = head.model_copy(update={"count": head.count + 1, "last": str(newest[1])})
    return head


def _was_headed(connection: Connection) -> bool:
    found = connection.execute("SELECT 1 FROM settings WHERE key = ?", (HEADED,)).fetchone()
    return found is not None


def _keep_head(head: Head) -> None:
    try:
        write_head(head)
    except SecretStoreError as error:
        log.warning("audit.head_unavailable", problem=error)


def verify_chain(connection: Connection) -> list[BrokenLink]:
    """Check every action's digest, in order, and that the log ends where it did.

    Returns:
        Every link that does not add up, rather than only the first: a report
        that stops at the first problem cannot tell a single altered row from a
        log that was rewritten wholesale. A problem with the log as a whole has
        no action to name, and comes last with `seq` 0.
    """
    rows = _stored_rows(connection)
    first_prev = rows[0][0].prev_hash if rows else None
    whole: list[str] = []
    head: Head | None = None
    try:
        head = read_head()
    except SecretStoreError:
        whole.append("the record of where the log ends could not be read")
    else:
        if head is None and _was_headed(connection):
            whole.append("the record of where the log ends is gone")
    if head is not None:
        head = head.settled(first_prev)

    # Without a head there is nothing to say what the first row follows.
    start = (first_prev or GENESIS) if head is None else head.cut
    broken = _broken_links(rows, start)
    if head is not None:
        whole.extend(_wrong_end(rows, start, head))

    broken.extend(BrokenLink(action_id="", seq=0, problem=problem) for problem in whole)
    if broken:
        log.warning("audit.chain_broken", links=len(broken))
    return broken


def _broken_links(rows: list[tuple[ActionRow, str]], start: str) -> list[BrokenLink]:
    broken: list[BrokenLink] = []
    previous = start
    last_of: dict[str, str] = {}
    for row, stored in rows:
        follows = row.prev_hash == previous
        if not follows and row.seq > 1:
            # Before T2.71 a row followed the last one of its own command, which
            # may since have aged out. Nothing is lost by still accepting it: a
            # row missing between the two leaves the count short.
            own = last_of.get(row.command_id)
            follows = row.prev_hash == own if own is not None else start != GENESIS
        if not follows:
            broken.append(
                BrokenLink(
                    action_id=row.id,
                    seq=row.seq,
                    problem="the row before this one was changed or is missing",
                )
            )
        if row_digest(row) != stored:
            broken.append(
                BrokenLink(
                    action_id=row.id,
                    seq=row.seq,
                    problem="this row was changed after it was written",
                )
            )
        previous = last_of[row.command_id] = stored
    return broken


def _wrong_end(rows: list[tuple[ActionRow, str]], start: str, head: Head) -> list[str]:
    """What is wrong with where the log ends."""
    problems = []
    if head.lost:
        problems.append("the record of where the log ends was lost, and begun again")
    ends = [start, *(stored for _, stored in rows)]
    exact = len(rows) == head.count and ends[-1] == head.last
    # Scout stopped after writing the row and before noting it.
    one_behind = len(rows) == head.count + 1 and ends[-2] == head.last
    if exact or one_behind:
        return problems
    if len(rows) == head.count:
        problems.append("the log does not end with the last action Scout recorded")
    else:
        problems.append(f"Scout recorded {head.count} actions and the log holds {len(rows)}")
    return problems


def _stored_rows(connection: Connection) -> list[tuple[ActionRow, str]]:
    """Every row in the order it was written, with the digest stored beside it."""
    rows = connection.execute(
        "SELECT id, command_id, seq, plugin_id, tool, args_json, risk_tier, confirmation, "
        "status, error, undo_json, prev_hash, row_hash, created_at, undoes "
        "FROM actions ORDER BY rowid"
    ).fetchall()
    return [
        (
            ActionRow(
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
                undoes=record[14],
            ),
            str(record[12]),
        )
        for record in rows
    ]
