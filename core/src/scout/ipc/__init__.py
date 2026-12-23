"""The IPC protocol: typed messages, one envelope, validated on both sides.

The models in this package are the definition of the protocol. The shell's
TypeScript is generated from them by ``scripts/generate_ipc_types.py``, and CI
fails when the two disagree.
"""

from __future__ import annotations

from scout.ipc.messages import (
    MESSAGES,
    Message,
    MessageError,
    ToCoreMessage,
    ToShellMessage,
    parse_frame,
)
from scout.ipc.protocol import (
    PROTOCOL_VERSION,
    CloseCode,
    Direction,
    Frame,
    Payload,
    protocol_major,
)
from scout.ipc.server import (
    ALLOWED_ORIGIN,
    HANDSHAKE_SECONDS,
    IpcServer,
    TokenMissingError,
)

__all__ = [
    "ALLOWED_ORIGIN",
    "HANDSHAKE_SECONDS",
    "MESSAGES",
    "PROTOCOL_VERSION",
    "CloseCode",
    "Direction",
    "Frame",
    "IpcServer",
    "Message",
    "MessageError",
    "Payload",
    "ToCoreMessage",
    "ToShellMessage",
    "TokenMissingError",
    "parse_frame",
    "protocol_major",
]
