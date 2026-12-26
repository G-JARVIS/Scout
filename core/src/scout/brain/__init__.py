"""The brain: the provider adapter, the prompt, and the agent loop.

ADR 0003 (bring your own key) and ADR 0006 (own agent loop). This is the only
module that talks to an AI provider (`02-architecture.md` §2), and the only
thing it can do with what a model says is ask the Guard to run a tool.
"""

from __future__ import annotations

from scout.brain.configure import (
    KINDS,
    MODELS,
    SUPPORTED,
    ensure_provider,
    provider_for,
    provider_from,
)
from scout.brain.loop import (
    MAX_FAILURES,
    MAX_STEPS,
    MAX_TOOL_CALLS,
    REQUEST_SECONDS,
    TOOL_SECONDS,
    AgentLoop,
    Allowed,
    Disclosure,
    Ending,
    Turn,
)
from scout.brain.messages import Conversation, Image, Message, Role, ToolRequest, ToolSchema
from scout.brain.prompt import (
    MAX_MEMORIES,
    MAX_TURNS,
    MODES,
    SYSTEM_RULES,
    PromptInputs,
    build,
    tools_for,
)
from scout.brain.provider import (
    Budget,
    BudgetExceededError,
    Chunk,
    ChunkKind,
    FallbackProvider,
    Provider,
    ProviderError,
    Reply,
    Usage,
    collect,
)

__all__ = [
    "KINDS",
    "MAX_FAILURES",
    "MAX_MEMORIES",
    "MAX_STEPS",
    "MAX_TOOL_CALLS",
    "MAX_TURNS",
    "MODELS",
    "MODES",
    "REQUEST_SECONDS",
    "SUPPORTED",
    "SYSTEM_RULES",
    "TOOL_SECONDS",
    "AgentLoop",
    "Allowed",
    "Budget",
    "BudgetExceededError",
    "Chunk",
    "ChunkKind",
    "Conversation",
    "Disclosure",
    "Ending",
    "FallbackProvider",
    "Image",
    "Message",
    "PromptInputs",
    "Provider",
    "ProviderError",
    "Reply",
    "Role",
    "ToolRequest",
    "ToolSchema",
    "Turn",
    "Usage",
    "build",
    "collect",
    "ensure_provider",
    "provider_for",
    "provider_from",
    "tools_for",
]
