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
from typing import Any, Final, Self

__all__ = [
    "CONTENT",
    "CONTENT_IMAGE",
    "CONTENT_LABEL",
    "CONTENT_SOURCE",
    "DETAIL",
    "SHOT",
    "Result",
    "ResultError",
]

CONTENT: Final = "content"
"""`data` key holding content read off the machine. See `Result.gathered`."""

CONTENT_SOURCE: Final = "content_source"
CONTENT_LABEL: Final = "content_label"

CONTENT_IMAGE: Final = "content_image"
"""`data` key holding the path of a picture waiting to be allowed out (T2.29).

The same disclosure step as `CONTENT`, with the same question asked about it:
a picture is content read off this machine, and the user is shown it and asked
before any of it leaves. It is kept separate from `SHOT` because the two keys
answer different questions -- `SHOT` is "delete this when the request ends",
`CONTENT_IMAGE` is "ask before sending this" -- and a tool may well want one
without the other.
"""

DETAIL: Final = "detail"
"""`data` key holding what the brain's next step needs and nobody wants to hear:
the full path of a file whose name was just read out (F19).

The brain is told `message` and then this. It is not content read off the
machine for the user to be asked about -- that is `gathered` -- and it is
untrusted like the rest of a tool's answer.
"""

SHOT: Final = "shot"
"""`data` key holding the path of a screenshot in the cache folder.

The core deletes every file named this way when the request ends
(`F12-explain-screen.md` §4.4), which is why the key is spelled once here
rather than in each plugin that takes a picture.
"""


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

    @classmethod
    def gathered(
        cls,
        message: str,
        *,
        text: str = "",
        source: str,
        label: str,
        image: str = "",
        **data: object,
    ) -> Self:
        """A result that carries content read off this machine (T2.4).

        The distinction this constructor exists to make: `message` is what the
        user hears and what the model is told -- "I read 420 characters from
        the clipboard" -- while `text` is the content itself, which does **not**
        enter the conversation here. The core asks the user before any of it
        leaves the device (`F12-explain-screen.md` §4.2), and only then is it
        put in the prompt, labelled with where it came from.

        A tool that returned the content in `message` would have sent it on the
        next provider call, before anybody was asked. That is the mistake this
        makes hard to write.

        Args:
            message: One line for the user and the model. Must not contain the
                content.
            text: What was read.
            source: `clipboard`, `screen`, `web` or `file` -- a
                `scout.guard.Source` value, as a string so that the SDK does
                not depend on the Guard.
            label: How the preview names it: "the clipboard", "the active
                window".
            image: The path of a picture to hand over, if there is one (T2.29).
                Read by the core only after the user has allowed it, and sent
                only to a provider that can be given a picture.
            data: Anything else the brain needs, as `Result.ok` takes it.

        Raises:
            ResultError: If neither text nor a picture was handed over. A
                disclosure with nothing in it would ask the user a question
                about nothing.
        """
        if not text and not image:
            raise ResultError("a gathered result carries text, a picture, or both")
        return cls(
            succeeded=True,
            message=message,
            data={
                **data,
                CONTENT: text,
                CONTENT_SOURCE: source,
                CONTENT_LABEL: label,
                CONTENT_IMAGE: image,
            },
        )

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
