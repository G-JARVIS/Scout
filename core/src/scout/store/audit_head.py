"""Where the audit log ends, kept away from the audit log (ADR 0012).

A chain says that each row follows the one before it. It cannot say that the
last row is the last one, or that the first is where the log was cut when old
rows aged out: a log with its end removed adds up perfectly well. So those two
facts are written down somewhere a hand in the database does not reach, which on
this machine is Windows Credential Manager.

It holds no key and is not a secret. It is there because it is somewhere else.
"""

from __future__ import annotations

from typing import Final

from pydantic import BaseModel, ConfigDict, ValidationError

from scout.config.secrets import (
    SecretNotFoundError,
    delete_secret,
    read_secret,
    secret_ref_for,
    write_secret,
)
from scout.log import get_logger

__all__ = ["HEADED", "HEAD_REF", "Cut", "Head", "forget_head", "read_head", "write_head"]

log = get_logger(__name__)

HEAD_REF: Final = secret_ref_for("audit", "head")

HEADED: Final = "audit.headed"
"""The `settings` row that says a head was once written, so that one that has
gone missing is told from a log that is older than heads are."""


class Cut(BaseModel):
    """An age-out that was begun: what the log will look like when it is done."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    after: str
    count: int


class Head(BaseModel):
    """What the log looked like when Scout last wrote to it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    count: int
    last: str
    """The newest row's `row_hash`."""
    cut: str = ""
    """The `row_hash` of the newest row that aged out, or empty when none has."""
    lost: bool = False
    """An earlier head went missing, so what came before is anybody's guess."""
    pending: Cut | None = None

    def settled(self, first_prev: str | None) -> Head:
        """This head, with a begun age-out counted as done or as never done.

        The rows and this record are two writes, and Scout can stop between
        them. Which side it stopped on is in the table.

        Args:
            first_prev: The oldest row's `prev_hash`, or None for no rows.
        """
        if self.pending is None:
            return self
        done = first_prev is None or first_prev == self.pending.after
        changes = {"count": self.pending.count, "cut": self.pending.after} if done else {}
        return self.model_copy(update={**changes, "pending": None})


def read_head() -> Head | None:
    """The head, or None when there is none or it cannot be understood.

    Raises:
        SecretStoreError: Credential Manager could not be reached.
    """
    try:
        return Head.model_validate_json(read_secret(HEAD_REF, routine=True))
    except SecretNotFoundError:
        return None
    except ValidationError as error:
        log.warning("audit.head_unreadable", problem=error)
        return None


def write_head(head: Head) -> None:
    """Replace the head.

    Raises:
        SecretStoreError: Credential Manager could not be reached.
    """
    write_secret(HEAD_REF, head.model_dump_json(), routine=True)


def forget_head() -> None:
    """Remove the head, for "delete everything" only."""
    delete_secret(HEAD_REF)
