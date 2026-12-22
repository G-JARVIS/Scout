"""Tests for the event bus (T0.10).

The bus is the only way modules reach each other (`02-architecture.md` §2), so
the behaviour that matters is isolation: one slow or broken subscriber must not
be able to stop the pipeline, and nothing it carries may reach the logs at INFO.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest
import structlog
from pydantic import ValidationError

from scout.bus import (
    Event,
    EventBus,
    EventBusClosedError,
    EventBusFullError,
    ResultEvent,
    ToolCallEvent,
    TranscriptEvent,
    TriggerEvent,
)


@pytest.fixture
async def bus() -> AsyncIterator[EventBus]:
    async with EventBus() as started:
        yield started


async def test_publish_delivers_the_event_to_a_subscriber(bus: EventBus) -> None:
    seen: list[TranscriptEvent] = []

    async def handler(event: TranscriptEvent) -> None:
        seen.append(event)

    bus.subscribe(TranscriptEvent, handler)
    await bus.publish(TranscriptEvent(text="open notepad", is_final=True, language="en"))
    await bus.drain()

    assert len(seen) == 1
    assert seen[0].text == "open notepad"
    assert isinstance(seen[0], TranscriptEvent)


async def test_subscribers_of_another_type_are_not_called(bus: EventBus) -> None:
    transcripts: list[Event] = []
    results: list[Event] = []

    async def on_transcript(event: TranscriptEvent) -> None:
        transcripts.append(event)

    async def on_result(event: ResultEvent) -> None:
        results.append(event)

    bus.subscribe(TranscriptEvent, on_transcript)
    bus.subscribe(ResultEvent, on_result)
    await bus.publish(TranscriptEvent(text="hello", is_final=True, language="en"))
    await bus.drain()

    assert len(transcripts) == 1
    assert results == []


async def test_every_subscriber_of_a_type_is_called(bus: EventBus) -> None:
    calls: list[str] = []

    async def first(event: TriggerEvent) -> None:
        calls.append("first")

    async def second(event: TriggerEvent) -> None:
        calls.append("second")

    bus.subscribe(TriggerEvent, first)
    bus.subscribe(TriggerEvent, second)
    await bus.publish(TriggerEvent(source="hotkey"))
    await bus.drain()

    assert sorted(calls) == ["first", "second"]


async def test_subscribing_to_event_receives_every_kind(bus: EventBus) -> None:
    """The IPC bridge and the audit log need one subscription, not four."""
    seen: list[Event] = []

    async def handler(event: Event) -> None:
        seen.append(event)

    bus.subscribe(Event, handler)
    await bus.publish(TriggerEvent(source="wake_word"))
    await bus.publish(TranscriptEvent(text="what time is it", is_final=True, language="en"))
    await bus.publish(ToolCallEvent(tool="clock.now", arguments={}, risk_tier=0))
    await bus.publish(ResultEvent(ok=True, summary="12:30"))
    await bus.drain()

    assert [type(event).__name__ for event in seen] == [
        "TriggerEvent",
        "TranscriptEvent",
        "ToolCallEvent",
        "ResultEvent",
    ]


async def test_unsubscribe_stops_delivery(bus: EventBus) -> None:
    calls: list[str] = []

    async def handler(event: TriggerEvent) -> None:
        calls.append("called")

    unsubscribe = bus.subscribe(TriggerEvent, handler)
    await bus.publish(TriggerEvent(source="tray"))
    await bus.drain()
    unsubscribe()
    await bus.publish(TriggerEvent(source="tray"))
    await bus.drain()

    assert calls == ["called"]


async def test_unsubscribing_twice_is_harmless(bus: EventBus) -> None:
    async def handler(event: TriggerEvent) -> None:
        return None

    unsubscribe = bus.subscribe(TriggerEvent, handler)
    unsubscribe()
    unsubscribe()


async def test_a_failing_subscriber_does_not_stop_the_others(bus: EventBus) -> None:
    calls: list[str] = []

    async def broken(event: TriggerEvent) -> None:
        raise RuntimeError("subscriber is broken")

    async def healthy(event: TriggerEvent) -> None:
        calls.append("healthy")

    bus.subscribe(TriggerEvent, broken)
    bus.subscribe(TriggerEvent, healthy)
    await bus.publish(TriggerEvent(source="hotkey"))
    await bus.drain()

    assert calls == ["healthy"]


async def test_a_failing_subscriber_is_logged_with_context(bus: EventBus) -> None:
    async def broken(event: TriggerEvent) -> None:
        raise RuntimeError("subscriber is broken")

    bus.subscribe(TriggerEvent, broken)
    with structlog.testing.capture_logs() as logs:
        await bus.publish(TriggerEvent(source="hotkey"))
        await bus.drain()

    failures = [entry for entry in logs if entry["event"] == "bus.subscriber_failed"]
    assert len(failures) == 1
    assert failures[0]["subscriber"] == "broken"
    assert failures[0]["event_type"] == "trigger"
    assert failures[0]["log_level"] == "error"


async def test_a_hanging_subscriber_is_cancelled_at_the_timeout() -> None:
    calls: list[str] = []

    async def hangs(event: TriggerEvent) -> None:
        await asyncio.sleep(30)
        calls.append("finished")

    async def healthy(event: TriggerEvent) -> None:
        calls.append("healthy")

    async with EventBus(subscriber_timeout=0.05) as bus:
        bus.subscribe(TriggerEvent, hangs)
        bus.subscribe(TriggerEvent, healthy)
        with structlog.testing.capture_logs() as logs:
            await bus.publish(TriggerEvent(source="hotkey"))
            await bus.drain()

    assert calls == ["healthy"]
    assert any(entry["event"] == "bus.subscriber_timed_out" for entry in logs)


async def test_publish_raises_when_the_queue_is_full() -> None:
    """A caller on the audio path needs to hear this rather than block."""
    async with EventBus(queue_size=1) as bus:
        running = asyncio.Event()
        blocked = asyncio.Event()

        async def slow(event: TriggerEvent) -> None:
            running.set()
            await blocked.wait()

        bus.subscribe(TriggerEvent, slow)
        await bus.publish(TriggerEvent(source="hotkey"))
        await running.wait()  # the worker has taken it, so the queue is empty
        await bus.publish(TriggerEvent(source="hotkey"))  # queue now holds its one

        with pytest.raises(EventBusFullError):
            await bus.publish(TriggerEvent(source="hotkey"))

        blocked.set()


async def test_publish_after_close_is_refused() -> None:
    bus = EventBus()
    await bus.start()
    await bus.aclose()

    with pytest.raises(EventBusClosedError):
        await bus.publish(TriggerEvent(source="hotkey"))


async def test_close_delivers_what_was_already_published() -> None:
    seen: list[Event] = []

    async def handler(event: TriggerEvent) -> None:
        seen.append(event)

    bus = EventBus()
    await bus.start()
    bus.subscribe(TriggerEvent, handler)
    for _ in range(5):
        await bus.publish(TriggerEvent(source="hotkey"))
    await bus.aclose()

    assert len(seen) == 5


async def test_starting_twice_is_harmless(bus: EventBus) -> None:
    await bus.start()
    assert bus.is_running


async def test_events_are_frozen() -> None:
    event = TranscriptEvent(text="open notepad", is_final=True, language="en")

    with pytest.raises(ValidationError):
        event.text = "something else"


async def test_events_reject_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        # Validated rather than constructed: mypy rejects the bad keyword
        # outright, which is the point, but the runtime check still matters for
        # anything arriving as JSON.
        TriggerEvent.model_validate({"source": "hotkey", "nonsense": True})


async def test_events_carry_an_id_and_a_timezone_aware_timestamp() -> None:
    first = TriggerEvent(source="hotkey")
    second = TriggerEvent(source="hotkey")

    assert first.id != second.id
    assert first.ts.tzinfo is not None


async def test_tool_calls_declare_a_risk_tier() -> None:
    with pytest.raises(ValidationError):
        ToolCallEvent(tool="files.delete", arguments={}, risk_tier=9)


async def test_a_transcript_never_reaches_the_logs_at_info(bus: EventBus) -> None:
    """`04-security-privacy.md` §7: raw transcripts are DEBUG only."""
    spoken = "my card number is 4111111111111111"

    async def handler(event: TranscriptEvent) -> None:
        return None

    bus.subscribe(TranscriptEvent, handler)
    with structlog.testing.capture_logs() as logs:
        await bus.publish(TranscriptEvent(text=spoken, is_final=True, language="en"))
        await bus.drain()

    at_info = [entry for entry in logs if entry["log_level"] in {"info", "warning", "error"}]
    assert all(spoken not in repr(entry) for entry in at_info)


async def test_tool_arguments_never_reach_the_logs_at_info(bus: EventBus) -> None:
    async def handler(event: ToolCallEvent) -> None:
        return None

    bus.subscribe(ToolCallEvent, handler)
    with structlog.testing.capture_logs() as logs:
        await bus.publish(
            ToolCallEvent(
                tool="web.open",
                arguments={"url": "https://example.invalid/secret-token-abc123"},
                risk_tier=1,
            )
        )
        await bus.drain()

    at_info = [entry for entry in logs if entry["log_level"] in {"info", "warning", "error"}]
    assert all("secret-token-abc123" not in repr(entry) for entry in at_info)


async def test_subscriber_count_is_reported(bus: EventBus) -> None:
    async def handler(event: TriggerEvent) -> None:
        return None

    assert bus.subscriber_count(TriggerEvent) == 0
    unsubscribe = bus.subscribe(TriggerEvent, handler)
    assert bus.subscriber_count(TriggerEvent) == 1
    unsubscribe()
    assert bus.subscriber_count(TriggerEvent) == 0


async def test_the_bus_logs_its_lifecycle_without_payloads() -> None:
    with structlog.testing.capture_logs() as logs:
        async with EventBus() as bus:
            assert bus.is_running

    events = [entry["event"] for entry in logs]
    assert "bus.started" in events
    assert "bus.stopped" in events
