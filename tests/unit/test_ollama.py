"""The Ollama adapter against recorded replies, and what counts as here (F22, T3.14).

The wire is the one Ollama's own source and API page describe: a line of JSON for
each piece, tool arguments as an object, and no id on a call.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from scout.brain import (
    Budget,
    BudgetExceededError,
    Conversation,
    FallbackProvider,
    Message,
    ProviderError,
    Role,
    ToolRequest,
    ToolSchema,
    collect,
)
from scout.brain.ollama import OllamaProvider, find_model, is_this_laptop

LOCAL = {"name": "qwen3:4b"}
TOOLS = (
    ToolSchema(
        name="system.set_volume",
        description="Set the output volume",
        parameters={"percent": {"type": "integer"}},
    ),
)
DONE = {"message": {"content": ""}, "done": True, "prompt_eval_count": 120, "eval_count": 8}


def lines(*events: dict[str, Any]) -> str:
    return "".join(json.dumps(event) + "\n" for event in events)


class Ollama:
    """A stand-in for the server, keeping what it was asked."""

    def __init__(
        self,
        body: str = "",
        *,
        models: list[dict[str, Any]] | None = None,
        tools: tuple[str, ...] = ("qwen3:4b",),
        status: int = 200,
    ) -> None:
        self.body, self.status = body, status
        self.models = [LOCAL] if models is None else models
        self.tools = tools
        self.asked: list[tuple[str, dict[str, Any]]] = []
        self.client = httpx.AsyncClient(transport=httpx.MockTransport(self._answer))

    def _answer(self, request: httpx.Request) -> httpx.Response:
        sent = json.loads(request.content or b"{}")
        self.asked.append((request.url.path, sent))
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": self.models})
        if request.url.path == "/api/show":
            can = ["completion", "tools"] if sent["model"] in self.tools else ["completion"]
            return httpx.Response(200, json={"capabilities": can})
        return httpx.Response(self.status, text=self.body)

    def sent(self, path: str = "/api/chat") -> list[dict[str, Any]]:
        return [body for asked, body in self.asked if asked == path]


def talk(*more: Message) -> Conversation:
    conversation = Conversation()
    conversation.add(Message(role=Role.SYSTEM, text="You are Scout."))
    conversation.add(Message(role=Role.USER, text="set the volume to thirty"))
    for message in more:
        conversation.add(message)
    return conversation


def provider(ollama: Ollama, **options: Any) -> OllamaProvider:
    return OllamaProvider(model="qwen3:4b", client=ollama.client, **options)


async def test_the_text_arrives_in_pieces_and_is_counted() -> None:
    ollama = Ollama(
        lines({"message": {"content": "Volume "}}, {"message": {"content": "is 30."}}, DONE)
    )
    budget = Budget()

    reply = await collect(provider(ollama, budget=budget).stream(talk(), TOOLS))

    assert reply.text == "Volume is 30."
    assert (reply.usage.prompt_tokens, reply.usage.reply_tokens) == (120, 8)
    assert budget.spent == 128


async def test_a_tool_call_becomes_the_same_request_every_provider_makes() -> None:
    call = {"function": {"name": "system.set_volume", "arguments": {"percent": 30}}}
    ollama = Ollama(lines({"message": {"content": "", "tool_calls": [call, call]}}, DONE))

    reply = await collect(provider(ollama).stream(talk(), TOOLS))

    assert [each.tool for each in reply.tool_requests] == ["system.set_volume"] * 2
    assert reply.tool_requests[0].arguments == {"percent": 30}
    assert reply.tool_requests[0].id != reply.tool_requests[1].id, "or the answers get mixed up"


async def test_the_model_is_told_how_much_to_hold_and_which_tool_answered() -> None:
    ollama = Ollama(lines(DONE))
    asked = ToolRequest(id="one", tool="system.set_volume", arguments={"percent": 30})

    await collect(
        provider(ollama).stream(
            talk(
                Message(role=Role.ASSISTANT, tool_requests=(asked,)),
                Message(role=Role.TOOL, text="Volume set to 30.", tool_call_id="one"),
            ),
            TOOLS,
        )
    )

    (sent,) = ollama.sent()
    assert sent["options"]["num_ctx"] >= 8192, "Ollama's own 4096 drops the rules without a word"
    assert sent["messages"][-1]["tool_name"] == "system.set_volume"
    assert sent["messages"][-2]["tool_calls"][0]["function"]["arguments"] == {"percent": 30}
    assert sent["tools"][0]["function"]["parameters"]["required"] == ["percent"]


async def test_a_conversation_that_would_be_cut_is_not_sent() -> None:
    ollama = Ollama(lines(DONE))
    with pytest.raises(ProviderError, match="more than the model"):
        await collect(provider(ollama).stream(talk(Message(role=Role.USER, text="x" * 80_000))))
    assert ollama.sent() == []


@pytest.mark.parametrize(
    "model",
    [
        {"name": "qwen3:4b", "remote_host": "https://ollama.com:443"},
        {"name": "qwen3:4b", "remote_model": "qwen3:480b"},
    ],
)
async def test_a_model_that_runs_on_ollamas_servers_is_sent_nothing(model: dict[str, Any]) -> None:
    """It is listed beside the local ones and answered at the local address."""
    ollama = Ollama(lines(DONE), models=[model])
    with pytest.raises(ProviderError, match="not on this laptop"):
        await collect(provider(ollama).stream(talk()))
    assert ollama.sent() == []


async def test_a_model_that_is_gone_says_so() -> None:
    ollama = Ollama(models=[])
    with pytest.raises(ProviderError, match="not in Ollama any more"):
        await collect(provider(ollama).stream(talk()))


async def test_an_error_half_way_is_an_error_and_is_not_repeated() -> None:
    ollama = Ollama(lines({"message": {"content": "Vol"}}, {"error": "the secret prompt was bad"}))
    with pytest.raises(ProviderError) as problem:
        await collect(provider(ollama).stream(talk()))
    assert "secret" not in str(problem.value)


@pytest.mark.parametrize("body", ["not json\n", "[1]\n"])
async def test_a_reply_that_is_not_one_is_refused(body: str) -> None:
    with pytest.raises(ProviderError, match="cannot read"):
        await collect(provider(Ollama(body)).stream(talk()))


async def test_a_day_that_is_spent_is_spent_here_too() -> None:
    budget = Budget(limit=1000)
    budget.ledger.add_tokens(budget.today(), 1000)
    with pytest.raises(BudgetExceededError):
        await collect(provider(Ollama(), budget=budget).stream(talk()))


def refusing(error: Callable[[], Exception]) -> httpx.AsyncClient:
    def answer(_request: httpx.Request) -> httpx.Response:
        raise error()

    return httpx.AsyncClient(transport=httpx.MockTransport(answer))


async def test_ac3_ollama_stopping_never_becomes_a_question_for_the_cloud() -> None:
    """Not even with another provider standing by."""

    class Cloud:
        name = "gemini"
        accepts_images = False
        asked = False

        def stream(self, *_: object) -> Any:
            self.asked = True
            raise AssertionError("the words left the laptop")

    cloud = Cloud()
    here = OllamaProvider(model="qwen3:4b", client=refusing(lambda: httpx.ConnectError("no")))

    with pytest.raises(ProviderError, match="not running") as problem:
        await collect(FallbackProvider(here, cloud).stream(talk()))
    assert not problem.value.retryable
    assert not cloud.asked


@pytest.mark.parametrize(
    ("url", "here"),
    [
        ("http://127.0.0.1:11434", True),
        ("http://localhost:11434", True),
        ("http://[::1]:11434", True),
        ("http://LOCALHOST", True),
        ("http://192.168.1.5:11434", False),
        ("http://127.0.0.1.example.com:11434", False),
        ("http://localhost@example.com", False),
        ("http://example.com/#localhost", False),
        ("https://ollama.com", False),
        ("localhost:11434", False),
        ("http://[bad", False),
        ("", False),
    ],
)
def test_ac7_only_this_laptop_is_this_laptop(url: str, here: bool) -> None:
    assert is_this_laptop(url) is here


def test_the_name_says_where_it_is() -> None:
    assert OllamaProvider(model="qwen3:4b").name == "ollama/qwen3:4b on this laptop"
    away = OllamaProvider(model="qwen3:4b", base_url="http://10.0.0.7:11434/")
    assert away.name == "ollama/qwen3:4b at 10.0.0.7:11434"
    assert not away.on_this_laptop


async def test_the_model_chosen_is_one_that_can_use_tools_here() -> None:
    models = [
        {"name": "big:cloud"},
        {"name": "other", "remote_host": "https://ollama.com"},
        {"name": "llava:7b"},
        {"name": "qwen3:4b"},
        {"name": "llama3.1:8b"},
    ]
    can = ("big:cloud", "other", "qwen3:4b", "llama3.1:8b")

    assert await find_model(client=Ollama(models=models, tools=can).client) == "qwen3:4b"
    chosen = await find_model(wanted="llama3.1:8b", client=Ollama(models=models, tools=can).client)
    assert chosen == "llama3.1:8b"


@pytest.mark.parametrize(
    ("client", "says"),
    [
        (refusing(lambda: httpx.ConnectError("no")), "not running"),
        (refusing(lambda: httpx.ReadTimeout("slow")), "not running"),
        (Ollama(models=[]).client, "can use tools"),
        (Ollama(tools=()).client, "can use tools"),
        (Ollama(models=[{"name": "big:cloud"}], tools=("big:cloud",)).client, "can use tools"),
    ],
)
async def test_ac5_what_is_missing_is_said(client: httpx.AsyncClient, says: str) -> None:
    with pytest.raises(ProviderError, match=says):
        await find_model(client=client)
