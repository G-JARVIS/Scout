"""The event bus: how modules reach each other (T0.10).

`02-architecture.md` §2 gives the bus one job — pass trigger, transcript, tool
call and result events between modules — and §2's module rules give it its
reason: modules talk through the bus, not by importing each other. Everything
here follows from that.

Three decisions worth stating, because the design spec does not fix them:

- **Publishing does not block on subscribers.** Events go on a bounded queue and
  a single worker delivers them. The audio path cannot afford to wait for a
  plugin, and a bounded queue is what keeps a flood of events from growing the
  process without limit (OWASP LLM10).
- **A subscriber cannot take the bus down.** Each one is awaited with a timeout
  and its failure is logged and dropped. One broken plugin must not stop
  dictation.
- **The bus never logs what it carries.** Transcripts and tool arguments are
  what flow through here, and `04-security-privacy.md` §7 keeps both out of the
  logs at INFO. Only event types and ids are logged above DEBUG.
"""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from types import TracebackType
from typing import Annotated, Any, Literal, Self, TypeVar, cast

from pydantic import BaseModel, ConfigDict, Field

from scout.log import get_logger

log = get_logger(__name__)

# The plugin timeout from the design spec. A subscriber that is slower than the
# slowest thing it can legitimately be waiting for is stuck, not busy.
DEFAULT_SUBSCRIBER_TIMEOUT = 10.0
DEFAULT_QUEUE_SIZE = 1000


def _new_id() -> str:
    return uuid.uuid4().hex


def _now() -> datetime:
    return datetime.now(UTC)


class Event(BaseModel):
    """Base for everything the bus carries.

    Subscribing to `Event` itself receives every kind, which is what the IPC
    bridge and the audit log need.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    type: str
    id: str = Field(default_factory=_new_id)
    ts: datetime = Field(default_factory=_now)
    # Ties an event to the request that caused it, matching `corr_id` in the IPC
    # envelope (`05-ipc-protocol.md` §2), so one request can be followed from
    # trigger to result across both.
    corr_id: str | None = None


class TriggerEvent(Event):
    """A request started: wake word, hotkey, tray or typed text."""

    type: Literal["trigger"] = "trigger"
    source: Literal["wake_word", "hotkey", "tray", "text"]


class TranscriptEvent(Event):
    """Speech turned into text. Partial until `is_final`."""

    type: Literal["transcript"] = "transcript"
    text: str
    is_final: bool
    language: str


class ToolCallEvent(Event):
    """A tool the Guard has been asked to allow.

    Carrying `risk_tier` and `is_untrusted` on the event keeps the Guard's two
    inputs together: the tier decides what confirmation is needed, and untrusted
    content in the turn forces confirmation for anything T2 or above
    (`04-security-privacy.md` §4).
    """

    type: Literal["tool_call"] = "tool_call"
    tool: str
    arguments: dict[str, Any]
    risk_tier: Annotated[int, Field(ge=0, le=4)]
    is_untrusted: bool = False


class ResultEvent(Event):
    """What came back, for the user and for the audit log."""

    type: Literal["result"] = "result"
    ok: bool
    summary: str
    error: str | None = None


EventT = TypeVar("EventT", bound=Event)
Subscriber = Callable[[EventT], Awaitable[None]]
# Subscribers are stored with their type erased: the registry is keyed by event
# class, and `subscribe` has already checked that handler and key agree.
_AnySubscriber = Callable[[Any], Awaitable[None]]


class EventBusError(Exception):
    """Base for every bus failure."""


class EventBusClosedError(EventBusError):
    """The bus has been closed and takes no more events."""


class EventBusFullError(EventBusError):
    """Subscribers are not keeping up and the queue is full."""


class EventBus:
    """An asynchronous publish/subscribe bus.

    Use it as an async context manager, or call `start` and `aclose` yourself:

        async with EventBus() as bus:
            bus.subscribe(TranscriptEvent, on_transcript)
            await bus.publish(TriggerEvent(source="wake_word"))
    """

    def __init__(
        self,
        *,
        queue_size: int = DEFAULT_QUEUE_SIZE,
        subscriber_timeout: float = DEFAULT_SUBSCRIBER_TIMEOUT,
    ) -> None:
        self._queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=queue_size)
        self._subscriber_timeout = subscriber_timeout
        self._subscribers: dict[type[Event], list[_AnySubscriber]] = {}
        self._worker: asyncio.Task[None] | None = None
        self._closed = False

    @property
    def is_running(self) -> bool:
        return self._worker is not None and not self._worker.done()

    async def start(self) -> None:
        """Start delivering. Calling it again does nothing."""
        if self._closed:
            raise EventBusClosedError("the bus has been closed")
        if self.is_running:
            return
        self._worker = asyncio.create_task(self._deliver_forever(), name="scout.bus")
        log.info("bus.started", queue_size=self._queue.maxsize)

    async def aclose(self) -> None:
        """Deliver what is already queued, then stop.

        Events published before the call are delivered; publishing afterwards
        raises `EventBusClosedError`.
        """
        if self._closed:
            return
        self._closed = True
        if self._worker is not None:
            await self._queue.join()
            self._worker.cancel()
            # Cancelling the worker is how it stops, so its CancelledError is
            # the expected outcome here, not a failure.
            with contextlib.suppress(asyncio.CancelledError):
                await self._worker
            self._worker = None
        log.info("bus.stopped")

    async def __aenter__(self) -> Self:
        await self.start()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    def subscribe(
        self, event_type: type[EventT], subscriber: Subscriber[EventT]
    ) -> Callable[[], None]:
        """Call `subscriber` for every `event_type` published from now on.

        Returns the function that undoes it. Subscribing to `Event` receives
        every kind.
        """
        subscribers = self._subscribers.setdefault(event_type, [])
        erased = cast("_AnySubscriber", subscriber)
        subscribers.append(erased)

        def unsubscribe() -> None:
            registered = self._subscribers.get(event_type)
            if registered is not None and erased in registered:
                registered.remove(erased)

        return unsubscribe

    def subscriber_count(self, event_type: type[Event]) -> int:
        """How many subscribers are registered for exactly this type."""
        return len(self._subscribers.get(event_type, []))

    async def publish(self, event: Event) -> None:
        """Queue an event for delivery. Does not wait for subscribers.

        Raises `EventBusClosedError` after `aclose`, and `EventBusFullError` when
        subscribers are too far behind — a caller on the audio path needs to
        hear that rather than block.
        """
        if self._closed:
            raise EventBusClosedError("the bus has been closed")
        if not self.is_running:
            await self.start()
        try:
            self._queue.put_nowait(event)
        except asyncio.QueueFull as exc:
            log.exception("bus.queue_full", event_type=event.type, queued=self._queue.qsize())
            raise EventBusFullError(f"the queue holds {self._queue.maxsize} events") from exc
        log.debug("bus.published", event_type=event.type, event_id=event.id, corr_id=event.corr_id)

    async def drain(self) -> None:
        """Wait until everything published so far has been delivered.

        For tests and for shutdown; nothing on the request path should need it.
        """
        await self._queue.join()

    async def _deliver_forever(self) -> None:
        while True:
            event = await self._queue.get()
            try:
                await self._deliver(event)
            finally:
                self._queue.task_done()

    async def _deliver(self, event: Event) -> None:
        subscribers = [
            subscriber
            for event_type in type(event).__mro__
            if issubclass(event_type, Event)
            for subscriber in self._subscribers.get(event_type, ())
        ]
        if not subscribers:
            return
        await asyncio.gather(
            *(self._call(subscriber, event) for subscriber in subscribers),
        )

    async def _call(self, subscriber: _AnySubscriber, event: Event) -> None:
        """Run one subscriber, absorbing whatever it does.

        Nothing a subscriber raises reaches the publisher: the bus is the seam
        between modules, and a failure on one side of it is the other side's
        news, not its crash.
        """
        name = getattr(subscriber, "__name__", repr(subscriber))
        try:
            async with asyncio.timeout(self._subscriber_timeout):
                await subscriber(event)
        except TimeoutError:
            log.exception(
                "bus.subscriber_timed_out",
                subscriber=name,
                event_type=event.type,
                event_id=event.id,
                timeout_s=self._subscriber_timeout,
            )
        except asyncio.CancelledError:
            raise  # shutdown, not a subscriber failure
        # Catching Exception is the point: isolation, as the docstring says.
        except Exception as exc:
            log.exception(
                "bus.subscriber_failed",
                subscriber=name,
                event_type=event.type,
                event_id=event.id,
                error=type(exc).__name__,
                message=str(exc),
            )
