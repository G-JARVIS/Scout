"""The Google AI Studio adapter (T1.17).

ADR 0003 names `gemini` as a default cloud option: a free tier and a fast first
token. This talks to the Generative Language API's `streamGenerateContent`.

Gemini's wire shape is its own — `contents` with `parts`, `functionDeclarations`
rather than `tools`, `functionCall` rather than `tool_calls` — and all of that
translation lives here. The core speaks `scout.brain.messages` and nothing else.

**The key goes in a header, never the URL.** Google's own documentation shows
`?key=`, and a key in a query string is a key in every log, proxy record and
crash report on the way. `x-goog-api-key` carries the same value where it
belongs.

The file is named for the company rather than for the model because a file name
here may not carry an assistant product name (T0.16). The API, the class and
the docs still say Gemini, which is what the spec calls it.
"""

from __future__ import annotations

import base64
import json
from collections.abc import AsyncIterator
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

__all__ = ["DEFAULT_MODEL", "GEMINI_SECRET_REF", "GeminiProvider"]

log = get_logger(__name__)

BASE_URL: Final = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_MODEL: Final = "gemini-2.5-flash"
"""The fast, free-tier model ADR 0003 is describing. A different one is a
setting, not a code change.

Pinned by name, so it goes stale: the API answers **404** for a model it has
retired, which is what a live request to the previous default now gets. The
provider row holds a model of the user's choosing for exactly this reason, and
this constant is only what a row gets when Scout creates one."""

GEMINI_SECRET_REF: Final = secret_ref_for("provider", "gemini")

RETRYABLE_STATUS: Final = frozenset({408, 429, 500, 502, 503, 504})


class GeminiProvider:
    """Gemini, through the Generative Language API."""

    def __init__(
        self,
        *,
        model: str = DEFAULT_MODEL,
        budget: Budget | None = None,
        client: httpx.AsyncClient | None = None,
        base_url: str = BASE_URL,
        secret_ref: str | None = None,
    ) -> None:
        self._model = model
        self._budget = budget or Budget()
        self._client = client
        self._base_url = base_url
        # `providers.secret_ref` names the entry, so a user with two keys can
        # keep them apart. The default is the one name the setup wizard writes.
        self._secret_ref = secret_ref or GEMINI_SECRET_REF

    @property
    def name(self) -> str:
        return f"gemini/{self._model}"

    @property
    def accepts_images(self) -> bool:
        """Gemini reads pictures (T2.29).

        Every Gemini model Scout can be pointed at -- 1.5 and later, flash and
        pro alike -- takes `inline_data`. A model that did not would answer
        with an API error naming the part it could not read, which is a
        failure the user sees rather than a screenshot sent nowhere.
        """
        return True

    async def stream(
        self, conversation: Conversation, tools: tuple[ToolSchema, ...] = ()
    ) -> AsyncIterator[Chunk]:
        self._budget.check()
        payload = _request_body(conversation, tools)
        url = f"{self._base_url}/models/{self._model}:streamGenerateContent?alt=sse"

        key = self._key()
        client = self._client or httpx.AsyncClient(timeout=REQUEST_TIMEOUT)
        owned = self._client is None
        usage = Usage()
        answered = False
        received = 0
        try:
            async with client.stream(
                "POST",
                url,
                json=payload,
                # The key belongs in a header. See this module's docstring.
                headers={"x-goog-api-key": key, "content-type": "application/json"},
            ) as response:
                if response.status_code != httpx.codes.OK:
                    raise _error_for(response)
                answered = True
                async for line in reply_lines(response):
                    for chunk in _chunks_from(line):
                        if chunk.usage is not None:
                            usage = chunk.usage
                        received += len(chunk.text)
                        yield chunk
        except httpx.TimeoutException as error:
            raise ProviderError(
                f"Gemini did not answer in time: {error}", retryable=True
            ) from error
        except httpx.HTTPError as error:
            raise ProviderError(f"Gemini could not be reached: {error}", retryable=True) from error
        finally:
            if answered:
                # Here rather than after: a reply that was cancelled or cut off
                # has still been paid for.
                usage = usage_or_estimate(usage, conversation, tools, received)
                self._budget.record(usage)
            if owned:
                await client.aclose()

        log.info(
            "brain.replied",
            provider=self.name,
            prompt_tokens=usage.prompt_tokens,
            reply_tokens=usage.reply_tokens,
            spent_today=self._budget.spent,
        )
        yield Chunk(kind=ChunkKind.DONE, usage=usage)

    def _key(self) -> str:
        """Read the key at the moment of use.

        Never held on the instance: a long-lived object with a key on it is a
        key in every heap dump and every repr for as long as Scout runs.
        """
        try:
            return read_secret(self._secret_ref)
        except SecretNotFoundError as error:
            raise ProviderError(
                f"no Gemini key is stored; add one with 'scout keys set gemini' "
                f"or under Scout / {self._secret_ref} in Credential Manager",
                retryable=False,
            ) from error


def _error_for(response: httpx.Response) -> ProviderError:
    if response.status_code in {401, 403}:
        return ProviderError(
            "Gemini rejected the key. Replace it in Credential Manager.", retryable=False
        )
    return ProviderError(
        f"Gemini answered {response.status_code}",
        retryable=response.status_code in RETRYABLE_STATUS,
    )


def _chunks_from(line: str) -> list[Chunk]:
    """Turn one server-sent-events line into chunks."""
    if not line.startswith("data:"):
        return []
    body = line.removeprefix("data:").strip()
    if not body or body == "[DONE]":
        return []
    try:
        event: dict[str, Any] = json.loads(body)
    except json.JSONDecodeError:
        # A partial line is not an error: the stream is text, and the next one
        # may complete the thought. A truncated reply shows up as a short
        # answer, which the user can see, rather than an exception they cannot.
        log.debug("brain.unreadable_chunk")
        return []

    chunks: list[Chunk] = []
    for candidate in event.get("candidates", []):
        for part in candidate.get("content", {}).get("parts", []):
            if text := part.get("text"):
                chunks.append(Chunk(kind=ChunkKind.TEXT, text=text))
            if call := part.get("functionCall"):
                chunks.append(
                    Chunk(
                        kind=ChunkKind.TOOL_REQUEST,
                        tool_request=ToolRequest(
                            # Gemini sends no call id, so the tool's own name
                            # stands in: it is what the result is matched back
                            # to, and Gemini does not ask for the same tool
                            # twice in one reply.
                            id=str(call.get("name", "")),
                            tool=str(call.get("name", "")),
                            arguments=dict(call.get("args", {})),
                        ),
                    )
                )
    if (counts := event.get("usageMetadata")) is not None:
        chunks.append(
            Chunk(
                kind=ChunkKind.TEXT,
                text="",
                usage=Usage(
                    prompt_tokens=int(counts.get("promptTokenCount", 0)),
                    reply_tokens=int(counts.get("candidatesTokenCount", 0)),
                ),
            )
        )
    return chunks


def _request_body(conversation: Conversation, tools: tuple[ToolSchema, ...]) -> dict[str, Any]:
    system = [m for m in conversation.messages if m.role is Role.SYSTEM]
    body: dict[str, Any] = {
        "contents": [_content_for(m) for m in conversation.messages if m.role is not Role.SYSTEM],
    }
    if system:
        body["systemInstruction"] = {"parts": [{"text": system[0].text}]}
    if tools:
        body["tools"] = [{"functionDeclarations": [_declaration_for(t) for t in tools]}]
    return body


def _content_for(message: Message) -> dict[str, Any]:
    if message.role is Role.TOOL:
        return {
            "role": "user",
            "parts": [
                {
                    "functionResponse": {
                        "name": message.tool_call_id,
                        "response": {"result": message.text},
                    }
                }
            ],
        }
    parts: list[dict[str, Any]] = []
    if message.text:
        parts.append({"text": message.text})
    for image in message.images:
        # `inline_data` rather than the Files API: a screenshot is used once,
        # in the next call, and uploading it would leave a copy on Google's
        # side with a lifetime Scout does not control (T2.29).
        parts.append(
            {
                "inlineData": {
                    "mimeType": image.media_type,
                    "data": base64.b64encode(image.data).decode("ascii"),
                }
            }
        )
    for request in message.tool_requests:
        parts.append({"functionCall": {"name": request.tool, "args": request.arguments}})
    return {"role": "model" if message.role is Role.ASSISTANT else "user", "parts": parts}


def _declaration_for(tool: ToolSchema) -> dict[str, Any]:
    """A tool as Gemini declares one.

    Gemini wants JSON Schema, and the manifest's parameter table is nearly that
    already — the translation is per-parameter rather than a reshaping, which is
    why the manifest format was worth keeping simple.
    """
    properties: dict[str, Any] = {}
    required: list[str] = []
    for name, declared in tool.parameters.items():
        if not isinstance(declared, dict):
            continue
        schema: dict[str, Any] = {"type": declared.get("type", "string")}
        if "enum" in declared:
            schema["enum"] = list(declared["enum"])
        if "maxLength" in declared:
            schema["maxLength"] = declared["maxLength"]
        properties[name] = schema
        if not declared.get("optional", False):
            required.append(name)

    declaration: dict[str, Any] = {"name": tool.name, "description": tool.description}
    if properties:
        declaration["parameters"] = {
            "type": "object",
            "properties": properties,
            "required": required,
        }
    return declaration
