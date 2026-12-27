"""The Groq adapter, and every OpenAI-shaped API with it (T1.17).

ADR 0003 names `groq` as a default cloud option and `openai_compat` as an
optional one. They are the same wire protocol, so they are the same adapter
with a different base URL and model — which is the reason this file is named
for the shape rather than the company.

The streaming shape is the fiddly part and the reason this is not three lines:
OpenAI-compatible APIs stream a tool call **in pieces**. The first chunk of a
`tool_calls` delta carries the id and the function name, and the arguments
arrive as fragments of JSON text across any number of later chunks. Nothing can
be parsed until the stream ends, so the fragments are accumulated per index and
assembled at the end. A naive adapter that parses each delta produces either
nothing or a tool call with half its arguments.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Final

import httpx

from scout.brain.messages import Conversation, Message, Role, ToolRequest, ToolSchema
from scout.brain.provider import (
    REQUEST_TIMEOUT,
    Budget,
    Chunk,
    ChunkKind,
    ProviderError,
    Usage,
    reply_lines,
    usage_or_estimate,
)
from scout.config.secrets import SecretNotFoundError, read_secret, secret_ref_for
from scout.log import get_logger

__all__ = ["GROQ_BASE_URL", "GROQ_MODEL", "OpenAiCompatProvider", "groq", "tool_for"]

log = get_logger(__name__)

GROQ_BASE_URL: Final = "https://api.groq.com/openai/v1"
GROQ_MODEL: Final = "llama-3.3-70b-versatile"
"""Groq's fast tool-calling model on the free tier.

Not a speech model: `scout.stt.cloud` uses Groq too, for Whisper, and they are
different services behind one key.
"""

RETRYABLE_STATUS: Final = frozenset({408, 429, 500, 502, 503, 504})


@dataclass(slots=True)
class _PartialCall:
    """A tool call arriving in fragments."""

    id: str = ""
    name: str = ""
    arguments: list[str] = field(default_factory=list)

    def finish(self) -> ToolRequest | None:
        if not self.name:
            return None
        text = "".join(self.arguments).strip() or "{}"
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            # The model produced something that is not JSON. Passing it on as
            # an empty call would run a tool with no arguments, which is a
            # different command; the loop is told instead.
            log.info("brain.unparsable_arguments", tool=self.name)
            return None
        if not isinstance(parsed, dict):
            return None
        return ToolRequest(id=self.id or self.name, tool=self.name, arguments=parsed)


class OpenAiCompatProvider:
    """Any API that speaks OpenAI's chat-completions shape."""

    def __init__(
        self,
        *,
        kind: str = "groq",
        model: str = GROQ_MODEL,
        base_url: str = GROQ_BASE_URL,
        secret_ref: str | None = None,
        budget: Budget | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._kind = kind
        self._model = model
        self._base_url = base_url
        self._secret_ref = secret_ref or secret_ref_for("provider", kind)
        self._budget = budget or Budget()
        self._client = client

    @property
    def name(self) -> str:
        return f"{self._kind}/{self._model}"

    @property
    def accepts_images(self) -> bool:
        """No, until an adapter here is written against a vision model (T2.29).

        The wire shape is not the problem -- a data URL in a `image_url` part
        is a few lines. What is missing is a model this adapter is pointed at
        that reads one: Groq's Llama models on this endpoint are text, and
        `openai_compat` covers whatever base URL the user configured, which
        Scout cannot ask about. Declaring False means a screenshot is never
        offered for sending to one of these, and the user is told why rather
        than getting the provider's own error back (T2.48).
        """
        return False

    async def stream(
        self, conversation: Conversation, tools: tuple[ToolSchema, ...] = ()
    ) -> AsyncIterator[Chunk]:
        self._budget.check()

        payload: dict[str, Any] = {
            "model": self._model,
            "messages": [_message_for(message) for message in conversation.messages],
            "stream": True,
            # Ask for usage on the final chunk; without this the budget can
            # only ever be guessed at.
            "stream_options": {"include_usage": True},
        }
        if tools:
            payload["tools"] = [tool_for(tool) for tool in tools]

        key = self._key()
        client = self._client or httpx.AsyncClient(timeout=REQUEST_TIMEOUT)
        owned = self._client is None
        partials: dict[int, _PartialCall] = {}
        usage = Usage()
        answered = False
        received = 0

        try:
            async with client.stream(
                "POST",
                f"{self._base_url}/chat/completions",
                json=payload,
                headers={"authorization": f"Bearer {key}", "content-type": "application/json"},
            ) as response:
                if response.status_code != httpx.codes.OK:
                    raise self._error_for(response)
                answered = True
                async for line in reply_lines(response):
                    event = _event_from(line)
                    if event is None:
                        continue
                    usage = _usage_in(event) or usage
                    for chunk in _text_chunks(event):
                        received += len(chunk.text)
                        yield chunk
                    _collect_calls(event, partials)
        except httpx.TimeoutException as error:
            raise ProviderError(
                f"{self._kind} did not answer in time: {error}", retryable=True
            ) from error
        except httpx.HTTPError as error:
            raise ProviderError(
                f"{self._kind} could not be reached: {error}", retryable=True
            ) from error
        finally:
            if answered:
                # Here rather than after: a reply that was cancelled or cut off
                # has still been paid for.
                usage = usage_or_estimate(usage, conversation, tools, received)
                self._budget.record(usage)
            if owned:
                await client.aclose()

        # Assembled only now: the arguments arrive as JSON fragments across any
        # number of chunks (see this module's docstring).
        for index in sorted(partials):
            request = partials[index].finish()
            if request is not None:
                yield Chunk(kind=ChunkKind.TOOL_REQUEST, tool_request=request)

        log.info(
            "brain.replied",
            provider=self.name,
            prompt_tokens=usage.prompt_tokens,
            reply_tokens=usage.reply_tokens,
            spent_today=self._budget.spent,
            tool_requests=len(partials),
        )
        yield Chunk(kind=ChunkKind.DONE, usage=usage)

    def _key(self) -> str:
        """Read the key at the moment of use, and never keep it."""
        try:
            return read_secret(self._secret_ref)
        except SecretNotFoundError as error:
            raise ProviderError(
                f"no {self._kind} key is stored; add one with "
                f"'scout keys set {self._kind}' or under Scout / {self._secret_ref} "
                "in Credential Manager",
                retryable=False,
            ) from error

    def _error_for(self, response: httpx.Response) -> ProviderError:
        if response.status_code in {401, 403}:
            return ProviderError(
                f"{self._kind} rejected the key. Replace it in Credential Manager.",
                retryable=False,
            )
        return ProviderError(
            f"{self._kind} answered {response.status_code}",
            retryable=response.status_code in RETRYABLE_STATUS,
        )


def groq(
    *,
    model: str = GROQ_MODEL,
    budget: Budget | None = None,
    client: httpx.AsyncClient | None = None,
) -> OpenAiCompatProvider:
    """Groq, which is this adapter with Groq's URL and model."""
    return OpenAiCompatProvider(
        kind="groq", model=model, base_url=GROQ_BASE_URL, budget=budget, client=client
    )


def _event_from(line: str) -> dict[str, Any] | None:
    if not line.startswith("data:"):
        return None
    body = line.removeprefix("data:").strip()
    if not body or body == "[DONE]":
        return None
    try:
        event: dict[str, Any] = json.loads(body)
    except json.JSONDecodeError:
        log.debug("brain.unreadable_chunk")
        return None
    return event


def _usage_in(event: dict[str, Any]) -> Usage | None:
    """The token counts, which come on the last event and on no other."""
    counts = event.get("usage")
    if counts is None:
        return None
    return Usage(
        prompt_tokens=int(counts.get("prompt_tokens", 0)),
        reply_tokens=int(counts.get("completion_tokens", 0)),
    )


def _text_chunks(event: dict[str, Any]) -> list[Chunk]:
    chunks: list[Chunk] = []
    for choice in event.get("choices", []):
        text = choice.get("delta", {}).get("content")
        if text:
            chunks.append(Chunk(kind=ChunkKind.TEXT, text=str(text)))
    return chunks


def _collect_calls(event: dict[str, Any], partials: dict[int, _PartialCall]) -> None:
    for choice in event.get("choices", []):
        for call in choice.get("delta", {}).get("tool_calls", []):
            index = int(call.get("index", 0))
            partial = partials.setdefault(index, _PartialCall())
            if identifier := call.get("id"):
                partial.id = str(identifier)
            function = call.get("function", {})
            if name := function.get("name"):
                partial.name = str(name)
            if fragment := function.get("arguments"):
                partial.arguments.append(str(fragment))


def _message_for(message: Message) -> dict[str, Any]:
    if message.role is Role.TOOL:
        return {
            "role": "tool",
            "tool_call_id": message.tool_call_id,
            "content": message.text,
        }
    body: dict[str, Any] = {"role": str(message.role), "content": message.text}
    if message.tool_requests:
        body["tool_calls"] = [
            {
                "id": request.id,
                "type": "function",
                "function": {
                    "name": request.tool,
                    "arguments": json.dumps(request.arguments),
                },
            }
            for request in message.tool_requests
        ]
    return body


def tool_for(tool: ToolSchema) -> dict[str, Any]:
    """A tool in OpenAI's shape, which Ollama takes too."""
    properties: dict[str, Any] = {}
    required: list[str] = []
    for name, declared in tool.parameters.items():
        if not isinstance(declared, dict):
            continue
        schema: dict[str, Any] = {"type": declared.get("type", "string")}
        if "enum" in declared:
            schema["enum"] = list(declared["enum"])
        properties[name] = schema
        if not declared.get("optional", False):
            required.append(name)

    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
            },
        },
    }
