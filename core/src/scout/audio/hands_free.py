"""The wake word, for as long as the core runs (T3.36).

`listener.py` knows when it may listen and `wake_word.py` knows the phrase. This
holds the two together with the user's setting: it loads a model only when the wake
word is on, swaps it when another phrase is chosen, and says what the listener is
doing in one word.

It never raises. A phrase that cannot be listened for is a wake word that does not
work, and the hotkey still does.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress
from typing import Final

from scout.audio.listener import WakeWordGate, WakeWordListener, policy_for
from scout.audio.source import MicrophoneSource
from scout.audio.wake_word import WakeWordError, detector_for
from scout.config import Settings
from scout.log import get_logger
from scout.power import on_mains_power

__all__ = ["OFF", "UNAVAILABLE", "HandsFree"]

log = get_logger(__name__)

OFF: Final = "off"
UNAVAILABLE: Final = "unavailable"
"""The model or the microphone could not be opened."""


class HandsFree:
    """Listens for the wake word while the setting and the four rules allow it.

    Args:
        heard: Called when the phrase is heard. It starts the capture.
        changed: Told what the listener is doing: `listening`, `off`, `muted`,
            `on_battery` or `unavailable`. A command in flight is not told: the orb
            is already showing it.
    """

    def __init__(
        self,
        *,
        heard: Callable[[], Awaitable[None]],
        changed: Callable[[str], None] = lambda _state: None,
    ) -> None:
        self._heard = heard
        self._changed = changed
        self._gate = WakeWordGate(on_mains=on_mains_power)
        self._listener: WakeWordListener | None = None
        self._running: asyncio.Task[None] | None = None
        self._phrase: str | None = None
        self._one_at_a_time = asyncio.Lock()
        self.state = OFF

    async def apply(self, settings: Settings, *, again: bool = False) -> None:
        """Do what the settings say from now on.

        Args:
            settings: The settings in force.
            again: Load the model even if the phrase is the same: one that was
                missing may have been downloaded since.
        """
        async with self._one_at_a_time:
            self._gate.apply_policy(policy_for(settings))
            phrase = settings.wake_word if settings.wake_word_choice.enabled else None
            if phrase is not None and phrase == self._phrase and not again:
                if self._listener is not None:
                    self._listener.notify_changed()
                return

            await self._stop()
            if phrase is None:
                self._say(OFF)
                return
            try:
                # Reading three models and their digests is work for a thread.
                detector = await asyncio.to_thread(detector_for, settings)
            except WakeWordError as problem:
                log.warning("wake_word.unavailable", problem=problem)
                self._say(UNAVAILABLE)
                return
            if detector is None:  # pragma: no cover - `enabled` said otherwise
                return
            self._phrase = phrase
            self._listener = WakeWordListener(
                lambda: MicrophoneSource(),  # noqa: PLW0108 - looked up when it is opened
                detector,
                gate=self._gate,
                on_detected=self._heard,
                on_state=self._say,
            )
            self._running = asyncio.create_task(self._listener.run())

    def set_muted(self, muted: bool) -> None:
        self._gate.set_muted(muted)
        self._notify()

    def set_busy(self, busy: bool) -> None:
        self._gate.set_busy(busy)
        self._notify()

    async def close(self) -> None:
        """Stop listening and release the device."""
        async with self._one_at_a_time:
            await self._stop()

    def _notify(self) -> None:
        if self._listener is not None:
            self._listener.notify_changed()

    async def _stop(self) -> None:
        running, self._running = self._running, None
        self._listener = None
        self._phrase = None
        if running is not None:
            # Cancelled rather than asked: a device that has stopped giving frames
            # would never get to the question.
            running.cancel()
            with suppress(asyncio.CancelledError):
                await running

    def _say(self, state: str) -> None:
        if state != self.state:
            self.state = state
            self._changed(state)
