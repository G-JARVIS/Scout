"""Taking everything out, and deleting everything (T2.1).

`06-data-model.md` §3 gives the user two whole-database controls: export
everything as a JSON zip, and delete everything. `05-ipc-protocol.md` §9 names
them `data.export` and `data.erase`, and requires the word ``DELETE`` typed for
the second.

The zip's layout was an open question in the data model; it is answered here.

    scout-export-20261224T101500Z.zip
      manifest.json          what this is, and a row count per table
      tables/profile.json    one file per table, a JSON array of row objects
      tables/actions.json
      ...

Every value is exported **as the database holds it**. That matters most for
`actions.args_json`, whose sensitive fields were masked on the way in: the
export cannot un-mask them because the real values were never written down. It
matters again for `providers.secret_ref`, which is the name of a Credential
Manager entry — the keys themselves are not in the database and are not in the
export. An export is readable by anyone who has the file, so it holds no secret
that the database did not already hold.

Deleting everything keeps exactly one row: `profile`, with its display name
cleared and its `schema_version` intact. Without it the next start would read
the schema as version 0 and try to create tables that already exist, so the
alternative to keeping it is a database that cannot be opened.
"""

from __future__ import annotations

import json
import struct
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from scout import __version__
from scout.log import get_logger
from scout.store.audit_head import forget_head
from scout.store.connection import Connection
from scout.store.migrations import schema_version

__all__ = [
    "ERASE_CONFIRMATION",
    "EXPORT_TABLES",
    "Export",
    "delete_all",
    "export_all",
]

log = get_logger(__name__)

ERASE_CONFIRMATION: Final = "DELETE"
"""`05-ipc-protocol.md` §9: `data.erase` carries this word, typed by the user."""

EXPORT_TABLES: Final = (
    "profile",
    "settings",
    "providers",
    "modes",
    "sessions",
    "messages",
    "commands",
    "actions",
    "plugins",
    "memories",
    "memory_vectors",
    "tasks",
    "suggestions",
    "feedback",
    "metrics_daily",
)
"""Every table in `06-data-model.md` §5, in the order it appears there. A table
added by a later migration has to be added here too, which is the point of a
written list rather than a query against `sqlite_master`: an export that
silently gains a table is an export nobody reviewed."""

DELETE_ORDER: Final = (
    "feedback",
    "suggestions",
    "actions",
    "messages",
    "commands",
    "sessions",
    "memory_vectors",
    "memories",
    "tasks",
    "plugins",
    "modes",
    "providers",
    "metrics_daily",
    "settings",
)
"""Children before parents, so no foreign key is broken on the way down.
`profile` is absent: it is cleared rather than deleted."""


@dataclass(frozen=True, slots=True)
class Export:
    """Where the zip went and how big it is."""

    path: Path
    bytes: int
    rows: dict[str, int]

    @property
    def total_rows(self) -> int:
        return sum(self.rows.values())


def _rows(connection: Connection, table: str) -> list[dict[str, Any]]:
    cursor = connection.execute(f"SELECT * FROM {table}")  # noqa: S608 - a name from EXPORT_TABLES
    # `description` is None only for a statement that returns no rows at all;
    # a SELECT always has one, so an empty table still names its columns.
    columns = [column[0] for column in cursor.description or ()]
    return [dict(zip(columns, _readable(row), strict=True)) for row in cursor.fetchall()]


def _readable(row: Sequence[object]) -> list[Any]:
    """Turn a row into values `json.dumps` will take.

    The only surprise is `memory_vectors.embedding`, which SQLite hands back as
    bytes. It is written as a list of floats, because a base64 blob in a JSON
    export is a thing nobody can read or check.
    """
    values: list[Any] = []
    for value in row:
        if isinstance(value, bytes | memoryview):
            raw = bytes(value)
            values.append(list(struct.unpack(f"<{len(raw) // 4}f", raw)))
        else:
            values.append(value)
    return values


def export_all(
    connection: Connection,
    destination: Path,
    *,
    now: datetime | None = None,
) -> Export:
    """Write every table to a JSON zip.

    Args:
        connection: An open, migrated database.
        destination: A directory for the zip, or the zip's own path.
        now: The moment in the file name, for tests.

    Returns:
        The path, the size and the row count per table.
    """
    moment = now or datetime.now(UTC)
    if destination.suffix == ".zip":
        path = destination
    else:
        stamp = moment.strftime("%Y%m%dT%H%M%SZ")
        path = destination / f"scout-export-{stamp}.zip"
    path.parent.mkdir(parents=True, exist_ok=True)

    rows: dict[str, int] = {}
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for table in EXPORT_TABLES:
            table_rows = _rows(connection, table)
            rows[table] = len(table_rows)
            archive.writestr(
                f"tables/{table}.json",
                json.dumps(table_rows, indent=2, ensure_ascii=False, default=str),
            )
        manifest = {
            "scout_version": __version__,
            "schema_version": schema_version(connection),
            "exported_at": moment.isoformat(),
            "tables": rows,
            "note": (
                "Values are exactly as stored. Sensitive tool arguments were masked when "
                "they were written and cannot be recovered. No credential is included: "
                "providers.secret_ref names a Windows Credential Manager entry."
            ),
        }
        archive.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))

    size = path.stat().st_size
    log.info("store.exported", tables=len(rows), rows=sum(rows.values()), bytes=size)
    return Export(path=path, bytes=size, rows=rows)


def delete_all(connection: Connection, *, confirmation: str) -> dict[str, int]:
    """Delete every row the user owns.

    Args:
        connection: An open, migrated database.
        confirmation: Must equal `ERASE_CONFIRMATION`.

    Returns:
        How many rows went from each table.

    Raises:
        ValueError: The confirmation was not the word the protocol requires.
            Checked here rather than only at the IPC edge, because this is the
            one function in the core that cannot be undone.
    """
    if confirmation != ERASE_CONFIRMATION:
        raise ValueError(f"erasing everything needs the word {ERASE_CONFIRMATION!r}, typed")

    removed: dict[str, int] = {}
    connection.execute("BEGIN")
    try:
        for table in DELETE_ORDER:
            cursor = connection.execute(f"DELETE FROM {table}")  # noqa: S608 - DELETE_ORDER
            removed[table] = int(cursor.rowcount)
        # The profile row stays so the schema version survives; the name does not.
        connection.execute("UPDATE profile SET display_name = '' WHERE id = 1")
        connection.execute("COMMIT")
    except Exception:
        connection.execute("ROLLBACK")
        raise

    # What the audit log ended with, which is now nothing (ADR 0012).
    forget_head()
    connection.execute("VACUUM")
    log.info("store.erased", tables=len(removed), rows=sum(removed.values()))
    return removed
