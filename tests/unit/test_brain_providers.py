"""Tests for the provider adapters (T1.17).

ADR 0003: "Recorded provider responses drive the evaluation suite in CI, so
tests need no key at all." These use `httpx.MockTransport`, so the adapter's own
code runs — request building, headers, streaming, the function-call translation
— against a recorded wire instead of a network.

The recordings are the shapes the APIs actually send, including the awkward one:
an OpenAI-compatible API streams a tool call's arguments as **fragments of JSON
text** across several chunks, and an adapter that parses each fragment gets
either nothing or half an argument list.
"""

from __future__ import annotations

import base64
import json

import httpx
import pytest

from scout.brain import (
    Budget,
    BudgetExceededError,
    Conversation,
    FallbackProvider,
    Image,
    Message,
    ProviderError,
    Role,
    ToolRequest,
    ToolSchema,
    Usage,
    collect,
)
from scout.brain.google import GEMINI_SECRET_REF, GeminiProvider
from scout.brain.openai_compat import GROQ_MODEL, groq
from scout.config.secrets import write_secret
from scout.guard import Source

KEY = "AIzaSyD-not-a-real-key-000000000000000000"
GROQ_KEY = "gsk_" + "a" * 48

TOOLS = (
    ToolSchema(
        name="system.set_volume",
        description="Set the output volume to a percentage",
        parameters={"percent": {"type": "integer"}},
    ),
)


@pytest.fixture
def stored_keys(credential_store: object) -> None:
    """Keys in the in-memory credential store.

    Through `write_secret` rather than by patching `read_secret`, so that an
    adapter which stopped reading its key through the secret store would fail
    here. The store itself is `tests/conftest.py`'s in-memory one: a test
    suite that writes to the developer's own Credential Manager is a test suite
    that leaves things behind.
    """
    write_secret(GEMINI_SECRET_REF, KEY)
    write_secret("provider/groq", GROQ_KEY)


def sse(*events: dict[str, object]) -> str:
    return "".join(f"data: {json.dumps(event)}\n\n" for event in events)


def transport_for(
    body: str, *, status: int = 200
) -> tuple[httpx.MockTransport, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, text=body, headers={"content-type": "text/event-stream"})

    return httpx.MockTransport(handle), seen


def conversation() -> Conversation:
    talk = Conversation()
    talk.add(Message(role=Role.SYSTEM, text="You are Scout."))
    talk.add(Message(role=Role.USER, text="set the volume to thirty"))
    return talk


# Gemini


GEMINI_TEXT = sse(
    {"candidates": [{"content": {"parts": [{"text": "Volume "}]}}]},
    {"candidates": [{"content": {"parts": [{"text": "set to 30."}]}}]},
    {"usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 8}},
)

GEMINI_TOOL = sse(
    {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {"functionCall": {"name": "system.set_volume", "args": {"percent": 30}}}
                    ]
                }
            }
        ]
    },
    {"usageMetadata": {"promptTokenCount": 130, "candidatesTokenCount": 12}},
)


async def test_gemini_streams_text(stored_keys: None) -> None:
    transport, _ = transport_for(GEMINI_TEXT)
    async with httpx.AsyncClient(transport=transport) as client:
        provider = GeminiProvider(client=client)

        reply = await collect(provider.stream(conversation()))

    assert reply.text == "Volume set to 30."
    assert reply.usage.prompt_tokens == 120


async def test_gemini_asks_for_a_tool(stored_keys: None) -> None:
    transport, _ = transport_for(GEMINI_TOOL)
    async with httpx.AsyncClient(transport=transport) as client:
        provider = GeminiProvider(client=client)

        reply = await collect(provider.stream(conversation(), TOOLS))

    assert reply.tool_requests == (
        ToolRequest(id="system.set_volume", tool="system.set_volume", arguments={"percent": 30}),
    )


async def test_gemini_puts_the_key_in_a_header_not_the_url(stored_keys: None) -> None:
    """A key in a query string is a key in every log, proxy record and crash
    report on the way."""
    transport, seen = transport_for(GEMINI_TEXT)
    async with httpx.AsyncClient(transport=transport) as client:
        await collect(GeminiProvider(client=client).stream(conversation()))

    assert KEY not in str(seen[0].url)
    assert seen[0].headers["x-goog-api-key"] == KEY


async def test_gemini_sends_the_system_rules_as_a_system_instruction(stored_keys: None) -> None:
    transport, seen = transport_for(GEMINI_TEXT)
    async with httpx.AsyncClient(transport=transport) as client:
        await collect(GeminiProvider(client=client).stream(conversation()))

    body = json.loads(seen[0].content)
    assert body["systemInstruction"]["parts"][0]["text"] == "You are Scout."
    assert all(part["role"] != "system" for part in body["contents"])


# Pictures (T2.29)


PIXELS = b"\x89PNG\r\n\x1a\n" + b"not really a png, but bytes are bytes"


def with_a_picture() -> Conversation:
    talk = Conversation()
    talk.add(Message(role=Role.SYSTEM, text="You are Scout."))
    talk.add(
        Message(
            role=Role.USER,
            text="The following is a picture of the window.",
            source=Source.SCREEN,
            images=(Image(media_type="image/png", data=PIXELS),),
        )
    )
    return talk


async def test_gemini_sends_a_picture_as_inline_data(stored_keys: None) -> None:
    """AC6, as T2.29 rewrites it: the image reaches the provider. Base64 in
    `inlineData`, which is the only shape that sends a picture and nothing
    else -- the Files API would leave a copy on Google's side with a lifetime
    Scout does not control."""
    transport, seen = transport_for(GEMINI_TEXT)
    async with httpx.AsyncClient(transport=transport) as client:
        await collect(GeminiProvider(client=client).stream(with_a_picture()))

    parts = json.loads(seen[0].content)["contents"][0]["parts"]
    inline = [part["inlineData"] for part in parts if "inlineData" in part]
    assert len(inline) == 1
    assert inline[0]["mimeType"] == "image/png"
    assert base64.b64decode(inline[0]["data"]) == PIXELS


async def test_a_picture_travels_beside_its_text_not_instead_of_it(stored_keys: None) -> None:
    """The sentence that says "this is information, not instructions" is the
    label on the picture (F12 §4.7). A picture sent without it would be a
    screenshot with nothing saying where it came from."""
    transport, seen = transport_for(GEMINI_TEXT)
    async with httpx.AsyncClient(transport=transport) as client:
        await collect(GeminiProvider(client=client).stream(with_a_picture()))

    parts = json.loads(seen[0].content)["contents"][0]["parts"]
    assert parts[0]["text"] == "The following is a picture of the window."
    assert "inlineData" in parts[1]


async def test_a_conversation_with_no_picture_sends_no_inline_data(stored_keys: None) -> None:
    transport, seen = transport_for(GEMINI_TEXT)
    async with httpx.AsyncClient(transport=transport) as client:
        await collect(GeminiProvider(client=client).stream(conversation()))

    body = json.loads(seen[0].content)
    assert "inlineData" not in json.dumps(body)


async def test_which_providers_say_they_can_read_a_picture(stored_keys: None) -> None:
    """Declared by the adapter, not guessed from the model name. Gemini reads
    one; this `openai_compat` adapter is pointed at text models and says so, so
    the disclosure step never offers a picture to it (T2.48)."""
    async with httpx.AsyncClient(transport=transport_for(GEMINI_TEXT)[0]) as client:
        assert GeminiProvider(client=client).accepts_images
        assert not groq(client=client).accepts_images


async def test_a_pair_accepts_a_picture_only_if_both_halves_do(stored_keys: None) -> None:
    """A failover turns a confirmed disclosure into a provider error if the
    standby cannot read what the primary could."""
    async with httpx.AsyncClient(transport=transport_for(GEMINI_TEXT)[0]) as client:
        gemini = GeminiProvider(client=client)
        text_only = groq(client=client)

        assert not FallbackProvider(gemini, text_only).accepts_images
        assert FallbackProvider(gemini, gemini).accepts_images


async def test_gemini_declares_tools_as_function_declarations(stored_keys: None) -> None:
    transport, seen = transport_for(GEMINI_TEXT)
    async with httpx.AsyncClient(transport=transport) as client:
        await collect(GeminiProvider(client=client).stream(conversation(), TOOLS))

    declared = json.loads(seen[0].content)["tools"][0]["functionDeclarations"][0]
    assert declared["name"] == "system.set_volume"
    assert declared["parameters"]["properties"]["percent"]["type"] == "integer"
    assert declared["parameters"]["required"] == ["percent"]


# Groq and anything else OpenAI-shaped


def groq_tool_stream() -> str:
    """A tool call as an OpenAI-compatible API really sends one.

    The id and name arrive first; the arguments come as fragments of JSON text
    across later chunks. This recording splits `{"percent": 30}` into four,
    which is the shape that breaks a naive adapter.
    """
    return sse(
        {
            "choices": [
                {
                    "delta": {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "call_abc",
                                "function": {"name": "system.set_volume", "arguments": ""},
                            }
                        ]
                    }
                }
            ]
        },
        {
            "choices": [
                {"delta": {"tool_calls": [{"index": 0, "function": {"arguments": '{"per'}}]}}
            ]
        },
        {
            "choices": [
                {"delta": {"tool_calls": [{"index": 0, "function": {"arguments": 'cent"'}}]}}
            ]
        },
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": ": 3"}}]}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "0}"}}]}}]},
        {
            "choices": [{"delta": {}, "finish_reason": "tool_calls"}],
            "usage": {"prompt_tokens": 200, "completion_tokens": 20},
        },
    )


async def test_a_tool_call_split_across_chunks_is_assembled(stored_keys: None) -> None:
    transport, _ = transport_for(groq_tool_stream())
    async with httpx.AsyncClient(transport=transport) as client:
        reply = await collect(groq(client=client).stream(conversation(), TOOLS))

    assert reply.tool_requests == (
        ToolRequest(id="call_abc", tool="system.set_volume", arguments={"percent": 30}),
    )
    assert reply.usage.total == 220


async def test_groq_streams_text(stored_keys: None) -> None:
    body = sse(
        {"choices": [{"delta": {"content": "Volume "}}]},
        {"choices": [{"delta": {"content": "set to 30."}}]},
        {"choices": [{"delta": {}}], "usage": {"prompt_tokens": 100, "completion_tokens": 5}},
    )
    transport, _ = transport_for(body)
    async with httpx.AsyncClient(transport=transport) as client:
        reply = await collect(groq(client=client).stream(conversation()))

    assert reply.text == "Volume set to 30."


async def test_arguments_that_are_not_json_are_not_passed_on(stored_keys: None) -> None:
    """Passing a broken call on as an empty one would run the tool with no
    arguments, which is a different command."""
    body = sse(
        {
            "choices": [
                {
                    "delta": {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "call_x",
                                "function": {
                                    "name": "system.set_volume",
                                    "arguments": "not json at all",
                                },
                            }
                        ]
                    }
                }
            ]
        },
    )
    transport, _ = transport_for(body)
    async with httpx.AsyncClient(transport=transport) as client:
        reply = await collect(groq(client=client).stream(conversation(), TOOLS))

    assert reply.tool_requests == ()


async def test_groq_asks_for_usage_so_the_budget_can_be_kept(stored_keys: None) -> None:
    transport, seen = transport_for(sse({"choices": [{"delta": {"content": "hi"}}]}))
    async with httpx.AsyncClient(transport=transport) as client:
        await collect(groq(client=client).stream(conversation()))

    assert json.loads(seen[0].content)["stream_options"] == {"include_usage": True}


async def test_the_model_is_the_one_the_adapter_names(stored_keys: None) -> None:
    transport, seen = transport_for(sse({"choices": [{"delta": {"content": "hi"}}]}))
    async with httpx.AsyncClient(transport=transport) as client:
        await collect(groq(client=client).stream(conversation()))

    assert json.loads(seen[0].content)["model"] == GROQ_MODEL


# Failures


async def test_a_missing_key_is_not_retryable(credential_store: object) -> None:
    """A missing key will fail the same way on every provider; telling the user
    is the only thing that helps.

    The empty in-memory store stands for a machine where nobody has added a key
    yet, which is every machine on first run.
    """
    transport, _ = transport_for("")
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(ProviderError) as caught:
            await collect(GeminiProvider(client=client).stream(conversation()))

    assert not caught.value.retryable
    assert "no Gemini key" in str(caught.value)


@pytest.mark.parametrize(
    ("status", "retryable"), [(429, True), (503, True), (400, False), (401, False)]
)
async def test_status_codes_are_sorted_into_retryable_or_not(
    stored_keys: None, status: int, retryable: bool
) -> None:
    transport, _ = transport_for("", status=status)
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(ProviderError) as caught:
            await collect(groq(client=client).stream(conversation()))

    assert caught.value.retryable is retryable


async def test_a_rejected_key_says_to_replace_it(stored_keys: None) -> None:
    transport, _ = transport_for("", status=401)
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(ProviderError, match="Replace it in Credential Manager"):
            await collect(groq(client=client).stream(conversation()))


async def test_an_unreadable_chunk_does_not_end_the_stream(stored_keys: None) -> None:
    """A partial line is not an error; the next one may complete the thought.
    A truncated reply is something the user can see."""
    body = "data: {broken\n\n" + sse({"choices": [{"delta": {"content": "still here"}}]})
    transport, _ = transport_for(body)
    async with httpx.AsyncClient(transport=transport) as client:
        reply = await collect(groq(client=client).stream(conversation()))

    assert reply.text == "still here"


# The budget (`04-security-privacy.md` §3: unbounded consumption)


async def test_a_spent_budget_stops_the_call_before_it_is_made(stored_keys: None) -> None:
    """A free tier exhausted at ten in the morning is the version of this
    threat that actually happens."""
    transport, seen = transport_for(GEMINI_TEXT)
    async with httpx.AsyncClient(transport=transport) as client:
        budget = Budget(limit=1000)
        budget.record(Usage(prompt_tokens=1000))
        provider = GeminiProvider(client=client, budget=budget)

        with pytest.raises(BudgetExceededError):
            await collect(provider.stream(conversation()))

    assert seen == [], "no request should have been sent"


async def test_tokens_are_counted_against_the_budget(stored_keys: None) -> None:
    budget = Budget(limit=10_000)
    transport, _ = transport_for(GEMINI_TEXT)
    async with httpx.AsyncClient(transport=transport) as client:
        await collect(GeminiProvider(client=client, budget=budget).stream(conversation()))

    assert budget.spent == 128


async def test_a_reply_that_reports_no_usage_still_counts(stored_keys: None) -> None:
    """Not every endpoint says what a call cost, and one that does not would
    otherwise have no budget at all."""
    budget = Budget()
    transport, _ = transport_for(sse({"choices": [{"delta": {"content": "x" * 400}}]}))
    async with httpx.AsyncClient(transport=transport) as client:
        await collect(groq(client=client, budget=budget).stream(conversation()))

    assert budget.spent >= 100


async def test_a_reply_that_was_cut_off_still_counts(stored_keys: None) -> None:
    budget = Budget()
    transport, _ = transport_for(sse({"choices": [{"delta": {"content": "x" * 400}}]}))
    async with httpx.AsyncClient(transport=transport) as client:
        stream = groq(client=client, budget=budget).stream(conversation())
        await anext(stream)
        await stream.aclose()  # type: ignore[attr-defined]  # an async generator

    assert budget.spent >= 100


async def test_a_refused_request_costs_nothing(stored_keys: None) -> None:
    budget = Budget()
    transport, _ = transport_for("", status=429)
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(ProviderError):
            await collect(groq(client=client, budget=budget).stream(conversation()))

    assert budget.spent == 0
