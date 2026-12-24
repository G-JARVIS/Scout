"""Hard mute (T1.11).

F1 §4.6 is unusually specific, and the specificity is the requirement:

> Hard mute (`mic.mute`) releases the microphone device and stops the wake-word
> listener. Nothing re-opens it until mute is lifted: **a muted Scout is mute in
> the operating system's eyes too, not only in its own**.

So this is not a flag that something checks before using audio. Muting releases
the device, and the thing that proves it is Windows: the microphone indicator in
the system tray goes out, and that is what a user in a meeting is actually
looking at. A Scout that kept the device open and discarded the frames would
leave that indicator lit, and would be lying.

The pieces already honour mute individually — `Capture` refuses to run,
`WakeWordGate` disarms — and what was missing is the one place that owns the
answer, so that "am I muted?" has a single source rather than three fields that
can disagree.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from scout.log import get_logger

__all__ = ["Microphone", "MicrophoneState"]

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class MicrophoneState:
    """What the shell shows and the tray reports.

    `listening` is whether a device is open right now, which is not the same as
    "not muted": the wake word may be off, or a command may be in flight.
    """

    muted: bool
    listening: bool

    def as_log_fields(self) -> dict[str, object]:
        return {"muted": self.muted, "listening": self.listening}


@dataclass(slots=True)
class Microphone:
    """The one place that knows whether Scout may hear anything.

    Args:
        release: Closes whatever device is open. Called on mute, not after it.
        on_change: Told about every change, so the shell and the tray never
            have to ask.
        is_listening: Whether a device is open, for the state the shell shows.
    """

    release: Callable[[], None] = lambda: None
    on_change: Callable[[MicrophoneState], None] = lambda _state: None
    is_listening: Callable[[], bool] = lambda: False
    _muted: bool = field(default=False, init=False)

    @property
    def muted(self) -> bool:
        return self._muted

    @property
    def state(self) -> MicrophoneState:
        # A muted microphone never reports listening, whatever the device
        # thinks: the two cannot both be true, and if they ever are the bug is
        # worth showing rather than hiding behind an `and`.
        return MicrophoneState(muted=self._muted, listening=not self._muted and self.is_listening())

    def set_muted(self, muted: bool) -> MicrophoneState:
        """Mute or unmute, releasing the device when muting.

        Returns the new state, so the caller has one thing to send on.
        """
        changed = muted != self._muted
        self._muted = muted
        if muted:
            # Released here, before anything is told: by the time the shell
            # draws a muted microphone, the device is already closed.
            self.release()
        if changed:
            state = self.state
            log.info("mic.mute_changed", **state.as_log_fields())
            self.on_change(state)
            return state
        return self.state

    def guard(self) -> None:
        """Raise if a capture is attempted while muted.

        Raises:
            MutedError: Scout is muted. Callers do not need to check first;
                this is the check.
        """
        if self._muted:
            from scout.audio.capture import MutedError  # noqa: PLC0415 - avoids a cycle

            raise MutedError("the microphone is muted")
