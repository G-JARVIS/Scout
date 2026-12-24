"""What a tool returns (T1.13).

`02-architecture.md` §4 shows the shape, and that example is the API plugins
will be written against:

```python
return Result.ok(f"Playing {query} on YouTube")
```

So `ok` is the constructor, and the field that says whether it worked is
`succeeded`. `03-command-pipeline.md` stage 8 adds the rest — a result carries
"a result plus undo data when the action is reversible" — and
`F7-system-controls.md` says which tools are undoable and what the undo is.

Undo data belongs to the result rather than to something the core works out
afterwards, because only the tool knows what the value was before it changed
it. A tool that claims to be reversible and returns nothing to undo with is a
bug, and `Result` refuses to be built that way.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Self

__all__ = ["Result", "ResultError"]


class ResultError(ValueError):
    """A result that contradicts itself."""


@dataclass(frozen=True, slots=True)
class Result:
    """The outcome of one tool call.

    Args:
        succeeded: Whether the action happened.
        message: One line for the user, spoken and shown. Written for a person
            to hear, not a log line.
        data: Anything the brain needs for its next step. Never shown as is.
        undo: What a later undo would need — the previous volume, say. Absent
            when the action cannot be taken back.
        code: A short machine-readable reason when it did not work, so the
            agent loop can tell "that app is not installed" from "the tool
            crashed" (`03-command-pipeline.md` stage 9 stops after two
            failures, and the two kinds deserve different handling).
    """

    succeeded: bool
    message: str
    data: dict[str, Any] = field(default_factory=dict)
    undo: dict[str, Any] | None = None
    code: str = ""

    def __post_init__(self) -> None:
        if not self.message.strip():
            raise ResultError("a result needs a message; the user hears this")
        if self.succeeded and self.code:
            raise ResultError("a successful result has no failure code")
        if not self.succeeded and self.undo is not None:
            # Nothing happened, so there is nothing to undo. An undo payload on
            # a failure is how a half-finished action gets undone twice.
            raise ResultError("a failed result has nothing to undo")

    @classmethod
    def ok(cls, message: str, **data: object) -> Self:
        """A plain success, as `02-architecture.md` §4 writes it."""
        return cls(succeeded=True, message=message, data=data)

    @classmethod
    def reversible(cls, message: str, *, undo: dict[str, Any], **data: object) -> Self:
        """A success that can be taken back, with what it would take."""
        if not undo:
            raise ResultError("a reversible result needs something to undo with")
        return cls(succeeded=True, message=message, data=data, undo=undo)

    @classmethod
    def failed(cls, message: str, *, code: str = "failed", **data: object) -> Self:
        """Something the user should hear about, not an exception.

        A tool that cannot find an application has not malfunctioned: F6 §4.2
        wants it to name what was not found rather than guess at something
        else.
        """
        return cls(succeeded=False, message=message, data=data, code=code)

    @property
    def undoable(self) -> bool:
        return self.undo is not None

    def as_log_fields(self) -> dict[str, object]:
        """INFO-safe: the outcome, never the message or the data.

        `04-security-privacy.md` §7 — a message can hold a file name, a search
        query or anything else the user said.
        """
        return {"ok": self.succeeded, "code": self.code, "undoable": self.undoable}
