"""One next step, offered after a command (F21, T3.13).

What follows what is a table in this file. It is not the model's and not a
plugin's: an offer made up by something that has just read a page would be the
page's offer. The line on screen is a sentence from the table too, so it holds
nothing the user said and no name of anything they opened.

An offer costs nothing to ignore. The row is written with no answer the moment the
offer is made, so silence needs nothing to happen, and neither does a core that
stops half way.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Final
from uuid import UUID, uuid4

from scout.guard import Guard, Tier
from scout.ipc import Frame
from scout.ipc import messages as m
from scout.log import get_logger
from scout.pipeline import Outcomes, Pipeline
from scout.plugins import PluginHost
from scout.router import Decision
from scout.store import Connection
from scout.store.models import Suggestion
from scout.store.repositories import Store

__all__ = ["NEXT", "REST", "SECONDS", "Next", "Suggestions"]

log = get_logger(__name__)

SECONDS: Final = 15.0
"""F21 §4.6: how long an offer stays."""

REST: Final = timedelta(minutes=10)
"""The least time between two offers, whatever became of the first."""


@dataclass(frozen=True, slots=True)
class Next:
    """What may follow a tool, and how it is put to the user."""

    text: str
    plugin: str
    tool: str
    arguments: dict[str, Any] = field(default_factory=dict)
    mode: str | None = None
    """The mode it would start, which has to be there still: modes are the user's
    to change and delete."""


NEXT: Final[dict[tuple[str, str], Next]] = {
    # The design spec's own example.
    ("files", "open_file"): Next(
        text="Start focus mode, with a timer and the sound off?",
        plugin="modes",
        tool="start_mode",
        arguments={"name": "focus"},
        mode="focus",
    ),
    ("modes", "stop_mode"): Next(
        text="See what is still on your list?", plugin="tasks", tool="list_tasks"
    ),
}
"""This tool, having just worked, may be followed by that one."""


@dataclass(frozen=True, slots=True)
class _Open:
    id: UUID
    next: Next
    timer: asyncio.TimerHandle


class Suggestions:
    """Makes at most one offer after a command, and runs it if the user says yes.

    Args:
        wanted: Whether the user wants any. Asked each time, since it is a setting.
        modes: The names of the modes there are.
    """

    def __init__(
        self,
        connection: Connection,
        *,
        host: PluginHost,
        guard: Guard,
        send: Callable[[Frame], Awaitable[None]],
        wanted: Callable[[], bool],
        modes: Callable[[], list[str]],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        seconds: float = SECONDS,
    ) -> None:
        self._rows = Store(connection).suggestions
        self._host = host
        self._guard = guard
        self._send = send
        self._wanted = wanted
        self._modes = modes
        self._clock = clock
        self._seconds = seconds
        self._open: _Open | None = None

    async def after(self, outcomes: Outcomes, decision: Decision) -> None:
        """Offer the next step for a command that is over, if there is one."""
        following = self._following(outcomes, decision)
        if following is None:
            return
        offer = uuid4()
        self._rows.add(
            Suggestion(
                id=str(offer),
                command_id=str(outcomes.command_id),
                text=following.text,
                created_at=self._clock(),
            )
        )
        timer = asyncio.get_running_loop().call_later(self._seconds, self.drop)
        self._open = _Open(id=offer, next=following, timer=timer)
        log.info("suggestion.offered", tool=f"{following.plugin}.{following.tool}")
        await self._send(
            m.SuggestionOffered(
                payload=m.SuggestionOfferedPayload(
                    suggestion_id=offer, command_id=outcomes.command_id, text=following.text
                )
            )
        )

    def _following(self, outcomes: Outcomes, decision: Decision) -> Next | None:
        """F21 §4.3: what comes next, when everything allows it."""
        # Only the rule route. A click is not one, so an offer that was taken up
        # leads to no other; and a turn of the model's that ran a tool has read
        # its answer, which is content from outside.
        if decision.route != "rule" or outcomes.status != "ok":
            return None
        following = NEXT.get((decision.plugin or "", decision.tool or ""))
        if following is None or not self._wanted() or self._too_soon():
            return None
        if following.mode is not None and following.mode not in self._modes():
            return None
        return following if self._may_run(following) else None

    def _may_run(self, following: Next) -> bool:
        loaded = self._host.plugins.get(following.plugin)
        declared = None if loaded is None else loaded.manifest.tool(following.tool)
        allowed = self._guard.allowed_tools
        return (
            declared is not None
            and declared.tier <= Tier.REVERSIBLE
            and (allowed is None or f"{following.plugin}.{following.tool}" in allowed)
        )

    def _too_soon(self) -> bool:
        return bool(self._rows.since(self._clock() - REST))

    async def answer(self, suggestion_id: UUID, *, accepted: bool, pipeline: Pipeline) -> None:
        """The user's click. An offer that is not open is not one, and runs nothing."""
        offer = self._open
        if offer is None or offer.id != suggestion_id:
            log.warning("suggestion.not_open")
            return
        self._close()
        self._rows.update(str(offer.id), accepted=accepted)
        log.info("suggestion.answered", accepted=accepted)
        if accepted:
            tool = f"{offer.next.plugin}.{offer.next.tool}"
            await pipeline.panel_action(
                offer.next.plugin,
                offer.next.tool,
                offer.next.arguments,
                said=f"panel: suggestion {tool}",
                risk_tier=int(Tier.REVERSIBLE),
            )

    def drop(self) -> None:
        """Take the offer away. The user did something else, or nothing."""
        if self._open is not None:
            self._close()
            log.info("suggestion.ignored")

    def _close(self) -> None:
        if self._open is not None:
            self._open.timer.cancel()
            self._open = None
