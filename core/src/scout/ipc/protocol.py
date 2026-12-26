"""The IPC envelope and the vocabulary both sides share (T0.14).

`05-ipc-protocol.md` §3. One envelope, one `type` field, a payload typed per
type. The Pydantic models here are the definition of the protocol; the
TypeScript in the shell is generated from them by ``scripts/generate_ipc_types.py``
and CI fails if the two drift apart, which answers the spec's first open
question: generated, not hand-written.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import IntEnum
from typing import Annotated, ClassVar, Final, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "PROTOCOL_VERSION",
    "CloseCode",
    "Direction",
    "Frame",
    "Payload",
    "protocol_major",
]

PROTOCOL_VERSION: Final = "1.0"

Direction = Literal["to_core", "to_shell"]

# Shared enumerations, each one named here so it becomes a named TypeScript type
# rather than being repeated inline at every use.
OrbState = Literal[
    "idle",
    "listening",
    "transcribing",
    "thinking",
    "confirming",
    "acting",
    "speaking",
]
Language = Literal["en-IN", "hi-IN", "hinglish"]
Route = Literal["rule", "llm", "dictation", "panel"]
"""How a request was decided.

`panel` is a click the user made in one of Scout's own screens (T2.43): the
task panel's tick and cross, the mode buttons. It runs the same tool the spoken
route would, through the same Guard, and is recorded as its own route so that
"the user clicked Done" and "the user said done" stay distinguishable in the
audit log forever after."""
ConfirmationKind = Literal["voice", "click", "typed"]
RiskTier = Annotated[int, Field(ge=0, le=4)]
Confidence = Annotated[float, Field(ge=0.0, le=1.0)]


class CloseCode(IntEnum):
    """Why the core closed a connection (`05-ipc-protocol.md` §2).

    The core never explains a rejection on the wire beyond the code: a client
    that failed the handshake is told that it failed, not why.
    """

    BAD_TOKEN = 4401
    HANDSHAKE_TIMEOUT = 4408
    ALREADY_CONNECTED = 4409
    FRAME_TOO_LARGE = 4413
    PROTOCOL_MISMATCH = 4426
    SHUTTING_DOWN = 1001


def protocol_major(version: str) -> int:
    """The major part of a ``MAJOR.MINOR`` string.

    Raises:
        ValueError: The version is not two dot-separated numbers. A malformed
            version is a mismatch, not something to interpret generously.
    """
    major, _, minor = version.partition(".")
    if not major.isdigit() or not minor.isdigit():
        raise ValueError(f"{version!r} is not a MAJOR.MINOR protocol version")
    return int(major)


class Payload(BaseModel):
    """Base for every payload.

    ``extra="forbid"`` is the whole point of a typed protocol: an unknown field
    is a version mismatch or an injection attempt, and either way the core does
    not guess.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")


class EmptyPayload(Payload):
    """For `ping` and `pong`, which carry nothing.

    Still an object: the spec says a payload is never ``null``.
    """


class Frame(BaseModel):
    """The envelope around every message, in both directions."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    direction: ClassVar[Direction]

    protocol: str = PROTOCOL_VERSION
    id: UUID = Field(default_factory=uuid4)
    ts: datetime = Field(default_factory=lambda: datetime.now(UTC))
    corr_id: UUID | None = None
