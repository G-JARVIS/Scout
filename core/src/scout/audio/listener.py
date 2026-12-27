"""When the wake word may listen, and the loop that does it (T1.3).

Two things live here, and they are kept apart on purpose. [`WakeWordGate`][] is
the policy — four plain rules about when listening is allowed — and it touches no
device, so every rule has a test. [`WakeWordListener`][] is the loop that obeys
it and holds the microphone.

The rules:

1. **Off is off.** `settings.wake_word` set to off means the detector is never
   loaded and no audio is read (`F1-activation.md` AC6).
2. **Mute outranks everything.** A muted Scout releases the device; nothing
   re-opens it until the mute is lifted (F1 §4.5).
3. **On battery, off by default.** The design spec's risk table asks for "wake
   word only when plugged in, unless the user turns it on", because an
   always-listening detector costs battery.
4. **One capture at a time.** While a command is being handled the wake word
   stands down (F1 §12, the question the spec left open).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Final

from scout.audio.format import FORMAT
from scout.audio.source import MicrophoneError
from scout.audio.wake_word import WakeWordError
from scout.config import Settings
from scout.log import get_logger
from scout.power import on_mains_power

if TYPE_CHECKING:  # pragma: no cover - imported for types only
    from scout.audio.source import AudioSource
    from scout.audio.wake_word import WakeWordDetector

__all__ = [
    "DisarmedBecause",
    "EndedBecause",
    "WakeWordGate",
    "WakeWordListener",
    "WakeWordPolicy",
    "policy_for",
]

log = get_logger(__name__)

POLL_SECONDS: Final = 5.0
"""How long a disarmed listener waits before re-reading the gate.

Mute and settings changes wake it immediately; power does not, because nothing
tells the core that a charger was plugged in.
"""

REOPEN_DELAY_S: Final = 1.0
"""How long to wait before reopening a device that stopped on its own."""


class EndedBecause(StrEnum):
    """Why a stretch of listening ended, which decides what happens next."""

    STOPPED = "stopped"
    """`stop` was called. Nothing reopens."""

    DISARMED = "disarmed"
    """A rule turned the wake word off. The loop waits for the next change."""

    DEVICE = "device"
    """The source stopped on its own: unplugged, or taken by another
    application. The loop waits a moment, then tries again."""


class DisarmedBecause(StrEnum):
    """Why the wake word is not listening. Shown in the tray, logged on change."""

    OFF = "off"
    """The user turned it off."""

    MUTED = "muted"
    """Hard mute. The device is released."""

    ON_BATTERY = "on_battery"
    """Not plugged in, and the user has not asked for it on battery."""

    BUSY = "busy"
    """A capture or a command is already in flight."""


@dataclass(frozen=True, slots=True)
class WakeWordPolicy:
    """The user's wake-word choices. T1.4 fills these from settings."""

    enabled: bool = True
    on_battery: bool = False
    """Listen while on battery. Off by default, per the design spec."""

    cooldown_ms: int = 2000
    """How long after a detection the wake word ignores itself.

    The model scores a sliding window, so one spoken phrase scores high several
    times in a row. Without this, "Hey Scout" would open two captures.
    """

    def __post_init__(self) -> None:
        if self.cooldown_ms < 0:
            raise ValueError("cooldown_ms cannot be negative")


class WakeWordGate:
    """Whether the wake word may listen right now.

    Args:
        policy: The user's choices.
        on_mains: Reads mains power. Injected so the rule can be tested without
            unplugging a laptop.
    """

    def __init__(
        self,
        policy: WakeWordPolicy | None = None,
        *,
        on_mains: Callable[[], bool] = on_mains_power,
    ) -> None:
        self._policy = policy or WakeWordPolicy()
        self._on_mains = on_mains
        self._muted = False
        self._busy = False

    @property
    def policy(self) -> WakeWordPolicy:
        return self._policy

    def apply_policy(self, policy: WakeWordPolicy) -> None:
        """Take a changed setting (T1.4).

        `settings.set` can turn the wake word off while it is listening, and the
        answer has to be the device closing, not a restart of Scout. The
        listener notices on its next pass; see `WakeWordListener.apply`.
        """
        self._policy = policy

    @property
    def muted(self) -> bool:
        return self._muted

    @property
    def busy(self) -> bool:
        return self._busy

    def set_muted(self, muted: bool) -> None:
        self._muted = muted

    def set_busy(self, busy: bool) -> None:
        self._busy = busy

    @property
    def disarmed_because(self) -> DisarmedBecause | None:
        """The first rule that stops listening, in the order they are listed."""
        if not self._policy.enabled:
            return DisarmedBecause.OFF
        if self._muted:
            return DisarmedBecause.MUTED
        if self._busy:
            return DisarmedBecause.BUSY
        if not self._policy.on_battery and not self._on_mains():
            return DisarmedBecause.ON_BATTERY
        return None

    @property
    def armed(self) -> bool:
        return self.disarmed_because is None


class WakeWordListener:
    """Listens for the wake word while the gate allows it.

    The microphone is opened when the gate arms and released when it disarms:
    an open device always means Scout is allowed to be listening.

    Args:
        open_source: Makes a fresh audio source. A factory, not a source,
            because the device is released and re-acquired around mutes.
        detector: The wake-word detector.
        gate: The policy.
        on_detected: Called when the wake word is heard. It opens the capture;
            this class does not, so that the trigger and what follows it stay
            testable apart.
        on_state: Told `listening`, the rule that stopped it, or `unavailable`.
            Not told `busy`, which happens with every command.
        clock: Monotonic time in seconds, for the cooldown.
    """

    def __init__(
        self,
        open_source: Callable[[], AudioSource],
        detector: WakeWordDetector,
        *,
        gate: WakeWordGate | None = None,
        on_detected: Callable[[], Awaitable[None]] | None = None,
        on_state: Callable[[str], None] = lambda _state: None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._open_source = open_source
        self._detector = detector
        self._gate = gate or WakeWordGate()
        self._on_detected = on_detected
        self._on_state = on_state
        self._clock = clock
        self._stopped = asyncio.Event()
        self._changed = asyncio.Event()
        self._last_detection: float | None = None
        self._listening = False
        self.detections = 0

    @property
    def gate(self) -> WakeWordGate:
        return self._gate

    @property
    def listening(self) -> bool:
        """Whether the device is open right now."""
        return self._listening

    def notify_changed(self) -> None:
        """Tell the loop that mute, power or busy state changed."""
        self._changed.set()

    def apply(self, settings: Settings, detector: WakeWordDetector | None = None) -> None:
        """Apply changed settings while the listener is running (T1.4).

        Turning the wake word off closes the device on the next pass; turning it
        on opens it again. A different phrase means a different detector, which
        the caller builds — this class does not load models, so that a listener
        can be tested without one.

        Args:
            settings: The new settings.
            detector: A detector built from them, when the phrase changed.
        """
        self._gate.apply_policy(policy_for(settings))
        if detector is not None:
            self._detector = detector
        self.notify_changed()

    def stop(self) -> None:
        """End the loop and release the device."""
        self._stopped.set()
        self._changed.set()

    async def run(self) -> None:
        """Listen until `stop`, arming and disarming as the gate dictates."""
        while not self._stopped.is_set():
            why = self._gate.disarmed_because
            if why is None:
                try:
                    ended = await self._listen()
                except MicrophoneError as problem:
                    # In use by another application, or not there. It may come back.
                    log.info("wake_word.no_device", problem=problem)
                    self._on_state("unavailable")
                    await self._wait_for_change()
                    continue
                except WakeWordError as problem:
                    # The model itself failed, and it would again.
                    log.warning("wake_word.failed", problem=problem)
                    self._on_state("unavailable")
                    return
                if ended is EndedBecause.DEVICE:
                    # The device stopped giving frames while listening was still
                    # allowed: unplugged, or taken by another application. Wait
                    # before trying again — without this, a dead microphone
                    # becomes a loop that opens it as fast as the driver can
                    # fail.
                    log.info("wake_word.device_ended")
                    await self._wait_for_change(REOPEN_DELAY_S)
            else:
                log.info("wake_word.disarmed", reason=why)
                if why is not DisarmedBecause.BUSY:
                    self._on_state(why.value)
                await self._wait_for_change()

    async def _wait_for_change(self, seconds: float | None = None) -> None:
        self._changed.clear()
        with suppress(TimeoutError):
            # A timeout as well as the event: power can change without anyone
            # telling the core, and the gate reads it on each pass.
            async with asyncio.timeout(POLL_SECONDS if seconds is None else seconds):
                await self._changed.wait()

    async def _listen(self) -> EndedBecause:
        """Hold the device until something stops it, and say what did."""
        log.info("wake_word.armed", model=getattr(self._detector, "name", "unknown"))
        self._detector.reset()
        self._listening = True
        ended = EndedBecause.DEVICE
        try:
            async with self._open_source() as source:
                self._on_state("listening")
                async for frame in source.frames():
                    if self._stopped.is_set():
                        ended = EndedBecause.STOPPED
                        break
                    if not self._gate.armed:
                        ended = EndedBecause.DISARMED
                        break
                    if self._detector.is_wake_word(frame) and self._past_cooldown():
                        await self._fire()
        finally:
            self._listening = False
            self._detector.reset()
        return ended

    def _past_cooldown(self) -> bool:
        now = self._clock()
        if (
            self._last_detection is not None
            and (now - self._last_detection) * 1000 < self._gate.policy.cooldown_ms
        ):
            return False
        self._last_detection = now
        return True

    async def _fire(self) -> None:
        self.detections += 1
        # The trigger kind and nothing else: no audio, no score history.
        log.info("wake_word.heard", trigger="wake_word", frame_ms=FORMAT.frame_ms)
        self._gate.set_busy(True)
        if self._on_detected is not None:
            await self._on_detected()


def policy_for(settings: Settings) -> WakeWordPolicy:
    """The policy the user's settings describe (T1.4).

    Only two settings reach the gate: whether the wake word is on at all, and
    whether it may run on battery. Which phrase it listens for is the
    detector's business, not the gate's.
    """
    return WakeWordPolicy(
        enabled=settings.wake_word_choice.enabled,
        on_battery=settings.wake_word_on_battery,
    )
