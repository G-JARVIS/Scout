"""What a conversation with a provider is made of (T1.17).

One shape for every provider. Gemini calls a message a `content` with `parts`
and Groq calls it a `message` with `tool_calls`; the core speaks neither, and
each adapter translates at the edge. That is the whole reason this file exists:
without it the agent loop would be written against whichever provider was
wired in first, and the second one would be a rewrite rather than a setting.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from scout.guard.untrusted import SOURCES, Source

__all__ = [
    "Conversation",
    "Message",
    "Role",
    "ToolRequest",
    "ToolSchema",
]


class Role(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


@dataclass(frozen=True, slots=True)
class ToolSchema:
    """A tool as the provider is told about it.

    Built from the manifest, never from the code: the description the model
    reads and the tier the Guard enforces have to come from the same place, or
    a plugin could describe itself as one thing and be checked as another.
    """

    name: str
    description: str
    parameters: dict[str, Any] = field(default_factory=dict)

    @property
    def qualified(self) -> str:
        return self.name


@dataclass(frozen=True, slots=True)
class ToolRequest:
    """A tool call the model asked for.

    `id` is the provider's own identifier for the call, carried back with the
    result so a model that asked for two things can tell the answers apart.
    """

    id: str
    tool: str
    arguments: dict[str, Any]

    @property
    def plugin(self) -> str:
        """The plugin, from a `plugin.tool` name."""
        return self.tool.split(".", 1)[0] if "." in self.tool else ""

    @property
    def bare_tool(self) -> str:
        return self.tool.split(".", 1)[1] if "." in self.tool else self.tool


@dataclass(frozen=True, slots=True)
class Message:
    """One turn in the conversation.

    Args:
        role: Who is speaking.
        text: What was said. For a tool message, what the tool returned.
        tool_requests: What the model asked to call, on an assistant message.
        tool_call_id: Which request this answers, on a tool message.
        source: Where the content came from, so that a tool result carrying
            web or file content can be marked untrusted the moment it enters
            the conversation rather than later (T1.15).
    """

    role: Role
    text: str = ""
    tool_requests: tuple[ToolRequest, ...] = ()
    tool_call_id: str = ""
    source: Source = Source.USER

    @property
    def is_untrusted(self) -> bool:
        """`06-data-model.md`'s `messages.is_untrusted`."""
        return self.source in SOURCES

    @property
    def wants_tools(self) -> bool:
        return bool(self.tool_requests)


@dataclass(slots=True)
class Conversation:
    """The messages sent to the provider, in order."""

    messages: list[Message] = field(default_factory=list)

    def add(self, message: Message) -> None:
        self.messages.append(message)

    @property
    def untrusted(self) -> bool:
        """Whether anything in this conversation came from an untrusted source."""
        return any(message.is_untrusted for message in self.messages)

    def __len__(self) -> int:
        return len(self.messages)
