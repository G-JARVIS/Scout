"""A model on this laptop, through Ollama (F22, T3.14).

Ollama has an OpenAI-shaped endpoint too, and this does not use it, because that
one has no way to say how much the model should read at once. Ollama's own
default is 4,096 tokens, and a conversation longer than that is cut from the
front without a word. Scout's rules and tools are at the front.

**"It is Ollama" does not mean "it stays here".** Two things can send the words
away, and each is checked rather than assumed:

- the address can be another computer's (`on_this_laptop`);
- the model can be one of Ollama's cloud models. Those are listed beside the
  local ones and answered through the same local address, by a server that is not
  local. Ollama says which they are, so it is asked before every request.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any, Final
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from scout.brain.messages import Conversation, Message, Role, ToolRequest, ToolSchema
from scout.brain.openai_compat import tool_for
from scout.brain.provider import (
    CHARS_PER_TOKEN,
    Budget,
    Chunk,
    ChunkKind,
    ProviderError,
    Usage,
    reply_lines,
    usage_or_estimate,
)
from scout.log import get_logger

__all__ = ["OLLAMA_URL", "OllamaProvider", "find_model", "is_this_laptop"]

log = get_logger(__name__)

OLLAMA_URL: Final = "http://127.0.0.1:11434"
"""Where Ollama listens unless it was told otherwise."""

CONTEXT: Final = 16_384
"""How many tokens the model is asked to hold: the prompt, the tools and a reply.

Scout's prompt and tools take about a sixth of it. More would cost memory that a
16 GB laptop needs for the model itself.
"""

ROOM_TO_ANSWER: Final = 1_024

ANSWER_TIMEOUT: Final = httpx.Timeout(60.0, connect=5.0)
"""Longer than a cloud provider gets: the first question of the day waits while the
model is read from the disk. The turn has its own limit (`brain/loop.py`)."""

LOOK_TIMEOUT: Final = httpx.Timeout(5.0)
"""For asking what is installed, which is a question about a list."""

_THIS_LAPTOP: Final = frozenset({"127.0.0.1", "::1", "localhost"})

NOT_RUNNING: Final = "Ollama is not running on this laptop. Start it and try again."
NO_TOOLS: Final = (
    "None of the models in Ollama can use tools, which Scout needs. "
    "Get one that can, such as qwen3, and try again."
)


class _Installed(BaseModel):
    """One model, as `/api/tags` lists it. Anything else in there is not read."""

    model_config = ConfigDict(extra="ignore")

    name: str
    remote_host: str = ""
    remote_model: str = ""

    @property
    def stays_here(self) -> bool:
        """Whether Ollama runs it here, rather than passing the words on.

        The name counts as well: Ollama reads `:cloud` and `-cloud` at the end of
        one as a request for its own servers, whatever the list says.
        """
        return not (self.remote_host or self.remote_model or self.name.endswith("cloud"))


class _Tags(BaseModel):
    model_config = ConfigDict(extra="ignore")

    models: list[_Installed] = Field(default_factory=list)


class _Show(BaseModel):
    model_config = ConfigDict(extra="ignore")

    capabilities: list[str] = Field(default_factory=list)


def is_this_laptop(url: str) -> bool:
    """Whether an address is this computer and no other (F22 §6)."""
    try:
        return urlsplit(url).hostname in _THIS_LAPTOP
    except ValueError:
        return False


def a_client(timeout: httpx.Timeout) -> httpx.AsyncClient:
    """A client that takes no notice of a proxy.

    One set for the whole computer would be handed the user's words on their way
    to an address that is this computer.
    """
    return httpx.AsyncClient(timeout=timeout, trust_env=False)


async def find_model(
    base_url: str = OLLAMA_URL,
    wanted: str | None = None,
    *,
    client: httpx.AsyncClient | None = None,
) -> str:
    """The model to use: the one wanted, or the first that can call tools.

    Raises:
        ProviderError: Ollama is not running, or has no model here that Scout can
            use. The message is for the user and says what to do.
    """
    owned = client is None
    client = client or a_client(LOOK_TIMEOUT)
    try:
        here = [each.name for each in await _installed(client, base_url) if each.stays_here]
        if wanted in here:
            here.remove(wanted)
            here.insert(0, wanted)
        for name in here:
            shown = await client.post(f"{base_url}/api/show", json={"model": name})
            if shown.status_code == httpx.codes.OK and "tools" in _read(_Show, shown).capabilities:
                return name
    except httpx.HTTPError as error:
        raise ProviderError(NOT_RUNNING) from error
    finally:
        if owned:
            await client.aclose()
    raise ProviderError(NO_TOOLS)


async def _installed(client: httpx.AsyncClient, base_url: str) -> list[_Installed]:
    answer = await client.get(f"{base_url}/api/tags")
    if answer.status_code != httpx.codes.OK:
        raise ProviderError(NOT_RUNNING)
    return _read(_Tags, answer).models


def _read[AnswerT: BaseModel](shape: type[AnswerT], answer: httpx.Response) -> AnswerT:
    try:
        return shape.model_validate_json(answer.content)
    except ValidationError as error:
        raise ProviderError("Ollama gave an answer Scout cannot read.") from error


class OllamaProvider:
    """One model in Ollama. No key, and a budget that counts what costs nothing."""

    def __init__(
        self,
        *,
        model: str,
        base_url: str = OLLAMA_URL,
        budget: Budget | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._budget = budget or Budget()
        self._client = client

    @property
    def on_this_laptop(self) -> bool:
        return is_this_laptop(self._base_url)

    @property
    def name(self) -> str:
        """Says where it is, because the question before sharing a screen names it."""
        where = "on this laptop" if self.on_this_laptop else f"at {urlsplit(self._base_url).netloc}"
        return f"ollama/{self._model} {where}"

    @property
    def accepts_images(self) -> bool:
        """Not yet: T3.28 is the one that sends pictures."""
        return False

    async def stream(
        self, conversation: Conversation, tools: tuple[ToolSchema, ...] = ()
    ) -> AsyncIterator[Chunk]:
        self._budget.check()
        offered = [tool_for(tool) for tool in tools]
        messages = _messages(conversation)
        if len(json.dumps([messages, offered])) // CHARS_PER_TOKEN > CONTEXT - ROOM_TO_ANSWER:
            # Ollama would drop the start and answer the rest. The length is of the
            # escaped text, so a script that costs more tokens a letter counts for more.
            raise ProviderError("That is more than the model in Ollama can read at once.")

        client = self._client or a_client(ANSWER_TIMEOUT)
        usage = Usage()
        answered = False
        received = calls = 0
        try:
            await self._check_it_stays_here(client)
            async with client.stream(
                "POST",
                f"{self._base_url}/api/chat",
                json={
                    "model": self._model,
                    "messages": messages,
                    "tools": offered,
                    "stream": True,
                    "options": {"num_ctx": CONTEXT},
                },
            ) as response:
                if response.status_code != httpx.codes.OK:
                    raise self._refused(response.status_code)
                answered = True
                async for line in reply_lines(response):
                    event = _event(line)
                    usage = _usage(event) or usage
                    for chunk in _chunks(event):
                        received += len(chunk.text)
                        calls += chunk.kind is ChunkKind.TOOL_REQUEST
                        yield chunk
        except httpx.ConnectError as error:
            raise ProviderError(
                NOT_RUNNING if self.on_this_laptop else f"{self.name} cannot be reached."
            ) from error
        except httpx.TimeoutException as error:
            raise ProviderError("The model in Ollama did not answer in time.") from error
        except httpx.HTTPError as error:
            raise ProviderError("Ollama stopped in the middle of the answer.") from error
        finally:
            if answered:
                usage = usage_or_estimate(usage, conversation, tools, received)
                self._budget.record(usage)
            if self._client is None:
                await client.aclose()

        log.info(
            "brain.replied",
            provider=f"ollama/{self._model}",
            prompt_tokens=usage.prompt_tokens,
            reply_tokens=usage.reply_tokens,
            spent_today=self._budget.spent,
            tool_requests=calls,
        )
        yield Chunk(kind=ChunkKind.DONE, usage=usage)

    async def _check_it_stays_here(self, client: httpx.AsyncClient) -> None:
        """Before each request: a name can come to mean another model."""
        for each in await _installed(client, self._base_url):
            if each.name == self._model:
                if each.stays_here:
                    return
                raise ProviderError(
                    f"{self._model} runs on Ollama's servers and not on this laptop, "
                    "so nothing was sent."
                )
        raise self._refused(httpx.codes.NOT_FOUND)

    def _refused(self, status: int) -> ProviderError:
        if status == httpx.codes.NOT_FOUND:
            return ProviderError(f"{self._model} is not in Ollama any more.")
        log.warning("brain.ollama_refused", status=status)
        return ProviderError("Ollama could not answer that.")


def _messages(conversation: Conversation) -> list[dict[str, Any]]:
    """The conversation in Ollama's shape, where an answer names its tool.

    Ollama gives a call no id, so the ones Scout made up are looked up here.
    """
    tools = {
        request.id: request.tool
        for message in conversation.messages
        for request in message.tool_requests
    }
    return [_message(message, tools) for message in conversation.messages]


def _message(message: Message, tools: dict[str, str]) -> dict[str, Any]:
    body: dict[str, Any] = {"role": str(message.role), "content": message.text}
    if message.role is Role.TOOL:
        body["tool_name"] = tools.get(message.tool_call_id, "")
    if message.tool_requests:
        body["tool_calls"] = [
            {"function": {"name": request.tool, "arguments": request.arguments}}
            for request in message.tool_requests
        ]
    return body


def _event(line: str) -> dict[str, Any]:
    if not line.strip():
        return {}
    try:
        event = json.loads(line)
    except json.JSONDecodeError as error:
        raise ProviderError("Ollama gave an answer Scout cannot read.") from error
    if not isinstance(event, dict):
        raise ProviderError("Ollama gave an answer Scout cannot read.")
    if "error" in event:
        # Its text may quote the request, so it is neither shown nor logged.
        raise ProviderError("The model in Ollama could not finish the answer.")
    return event


def _usage(event: dict[str, Any]) -> Usage | None:
    if event.get("done") is not True:
        return None
    # The first is missing when Ollama still had the prompt from last time.
    return Usage(
        prompt_tokens=int(event.get("prompt_eval_count", 0)),
        reply_tokens=int(event.get("eval_count", 0)),
    )


def _chunks(event: dict[str, Any]) -> list[Chunk]:
    message = event.get("message")
    if not isinstance(message, dict):
        return []
    chunks: list[Chunk] = []
    if text := message.get("content"):
        chunks.append(Chunk(kind=ChunkKind.TEXT, text=str(text)))
    for call in message.get("tool_calls") or []:
        function = call.get("function", {}) if isinstance(call, dict) else {}
        name, arguments = function.get("name"), function.get("arguments", {})
        if isinstance(name, str) and name and isinstance(arguments, dict):
            request = ToolRequest(id=uuid4().hex, tool=name, arguments=arguments)
            chunks.append(Chunk(kind=ChunkKind.TOOL_REQUEST, tool_request=request))
        else:
            log.info("brain.unparsable_arguments")
    return chunks
