"""Tests for the wake-word gate and listener (T1.3).

The gate's four rules are the privacy promises of F1 in code — off, muted, on
battery, busy — so each one is tested on its own and in the order they override
each other. The listener is tested with a fake detector and an in-memory source,
because what matters here is when the microphone is open, not what the model
thinks of a frame. The real models are covered in
`tests/integration/test_wake_word_model.py`.
"""

from __future__ import annotations

import asyncio

import pytest

from scout.audio import (
    FORMAT,
    DisarmedBecause,
    MemorySource,
    WakeWordGate,
    WakeWordListener,
    WakeWordPolicy,
)
from scout.audio.source import AudioSource

WAKE = b"\x20\x4e" * FORMAT.frame_samples
QUIET = FORMAT.silence()


class FakeDetector:
    """Hears the wake word in any frame that is not digital silence."""

    name = "fake"

    def __init__(self) -> None:
        self.resets = 0
        self.frames = 0

    def is_wake_word(self, frame: bytes) -> bool:
        self.frames += 1
        return frame != QUIET

    def reset(self) -> None:
        self.resets += 1


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def plugged_in() -> bool:
    return True


def on_battery() -> bool:
    return False


# The gate


def test_a_plugged_in_default_is_armed() -> None:
    gate = WakeWordGate(on_mains=plugged_in)

    assert gate.armed
    assert gate.disarmed_because is None


def test_off_means_off() -> None:
    gate = WakeWordGate(WakeWordPolicy(enabled=False), on_mains=plugged_in)

    assert gate.disarmed_because is DisarmedBecause.OFF


def test_battery_disarms_by_default() -> None:
    """The design spec: the wake word runs when plugged in unless asked for."""
    gate = WakeWordGate(on_mains=on_battery)

    assert gate.disarmed_because is DisarmedBecause.ON_BATTERY


def test_a_user_can_ask_for_it_on_battery() -> None:
    gate = WakeWordGate(WakeWordPolicy(on_battery=True), on_mains=on_battery)

    assert gate.armed


def test_mute_disarms() -> None:
    gate = WakeWordGate(on_mains=plugged_in)
    gate.set_muted(True)

    assert gate.disarmed_because is DisarmedBecause.MUTED


def test_mute_outranks_being_busy() -> None:
    """F1 §6: hard mute outranks everything, so it is the reason reported."""
    gate = WakeWordGate(on_mains=plugged_in)
    gate.set_muted(True)
    gate.set_busy(True)

    assert gate.disarmed_because is DisarmedBecause.MUTED


def test_off_outranks_mute() -> None:
    gate = WakeWordGate(WakeWordPolicy(enabled=False), on_mains=plugged_in)
    gate.set_muted(True)

    assert gate.disarmed_because is DisarmedBecause.OFF


def test_a_command_in_flight_disarms() -> None:
    """One capture at a time, which is F1's own answer to an open question."""
    gate = WakeWordGate(on_mains=plugged_in)
    gate.set_busy(True)

    assert gate.disarmed_because is DisarmedBecause.BUSY


def test_power_is_read_each_time_it_is_asked() -> None:
    """Unplugging must disarm without anybody restarting the listener."""
    mains = [True]
    gate = WakeWordGate(on_mains=lambda: mains[0])

    assert gate.armed
    mains[0] = False

    assert gate.disarmed_because is DisarmedBecause.ON_BATTERY


def test_a_negative_cooldown_is_refused() -> None:
    with pytest.raises(ValueError, match="cooldown_ms"):
        WakeWordPolicy(cooldown_ms=-1)


# The listener


def listener_for(
    frames: list[bytes],
    *,
    gate: WakeWordGate | None = None,
    clock: FakeClock | None = None,
) -> tuple[WakeWordListener, list[MemorySource], list[int]]:
    """A listener over fresh sources, recording each one it opens."""
    sources: list[MemorySource] = []
    fired: list[int] = []

    def open_source() -> AudioSource:
        source = MemorySource(list(frames))
        sources.append(source)
        return source

    async def on_detected() -> None:
        fired.append(1)

    listener = WakeWordListener(
        open_source,
        FakeDetector(),
        gate=gate or WakeWordGate(on_mains=plugged_in),
        on_detected=on_detected,
        clock=clock or FakeClock(),
    )
    return listener, sources, fired


async def test_one_phrase_opens_one_capture() -> None:
    """The model scores a sliding window, so one phrase scores high repeatedly.

    The gate going busy is what normally stops the second fire; this drives the
    cooldown directly by clearing busy as the pipeline will, so the cooldown is
    tested rather than shadowed.
    """
    clock = FakeClock()
    gate = WakeWordGate(on_mains=plugged_in)
    fired: list[float] = []

    def open_source() -> AudioSource:
        return MemorySource([WAKE] * 20)

    async def on_detected() -> None:
        fired.append(clock.now)
        gate.set_busy(False)  # the command finished immediately

    listener = WakeWordListener(
        open_source,
        FakeDetector(),
        gate=gate,
        on_detected=on_detected,
        clock=clock,
    )
    task = asyncio.create_task(listener.run())
    await asyncio.sleep(0.05)

    assert fired == [1000.0], "every frame is the wake word, but only one fired"

    clock.advance(1.0)  # still inside the 2 s cooldown
    await asyncio.sleep(0.05)

    assert len(fired) == 1, "a second capture inside the cooldown"

    clock.advance(2.0)
    await asyncio.sleep(0.05)
    listener.stop()
    await task

    assert len(fired) == 2, "the wake word must work again after the cooldown"


async def test_a_detection_marks_the_gate_busy() -> None:
    """Firing stands the wake word down until the command is done."""
    gate = WakeWordGate(on_mains=plugged_in)
    listener, _, fired = listener_for([WAKE], gate=gate)
    task = asyncio.create_task(listener.run())
    await asyncio.sleep(0.05)
    listener.stop()
    await task

    assert fired == [1]
    assert gate.busy
    assert gate.disarmed_because is DisarmedBecause.BUSY


async def test_silence_never_fires() -> None:
    listener, _, fired = listener_for([QUIET] * 10)
    task = asyncio.create_task(listener.run())
    await asyncio.sleep(0.05)
    listener.stop()
    await task

    assert fired == []


async def test_a_disarmed_listener_opens_no_device() -> None:
    """AC6: with the wake word off, no audio is read at all."""
    gate = WakeWordGate(WakeWordPolicy(enabled=False), on_mains=plugged_in)
    listener, sources, fired = listener_for([WAKE] * 5, gate=gate)
    task = asyncio.create_task(listener.run())
    await asyncio.sleep(0.05)
    listener.stop()
    await task

    assert sources == [], "the microphone must not be opened while disarmed"
    assert fired == []
    assert not listener.listening


async def test_mute_releases_the_device() -> None:
    """F1 §4.5: a muted Scout is mute to the operating system too."""
    gate = WakeWordGate(on_mains=plugged_in)
    listener, sources, _ = listener_for([QUIET] * 200, gate=gate)
    task = asyncio.create_task(listener.run())
    await asyncio.sleep(0.05)
    opened_the_device = listener.listening

    gate.set_muted(True)
    listener.notify_changed()
    await asyncio.sleep(0.05)

    assert opened_the_device, "armed and plugged in, so it should have been listening"
    assert not listener.listening
    assert sources[0].closed

    listener.stop()
    await task


async def test_the_detector_is_reset_around_a_mute() -> None:
    """A phrase half-heard before a mute must not complete itself after it."""
    gate = WakeWordGate(on_mains=plugged_in)
    sources: list[MemorySource] = []

    def open_source() -> AudioSource:
        source = MemorySource([QUIET] * 200)
        sources.append(source)
        return source

    detector = FakeDetector()
    listener = WakeWordListener(open_source, detector, gate=gate, clock=FakeClock())
    task = asyncio.create_task(listener.run())
    await asyncio.sleep(0.05)
    gate.set_muted(True)
    listener.notify_changed()
    await asyncio.sleep(0.05)
    listener.stop()
    await task

    assert detector.resets >= 2, "reset on arming and again on release"


async def test_stopping_ends_the_loop() -> None:
    listener, _, _ = listener_for([QUIET] * 1000)
    task = asyncio.create_task(listener.run())
    await asyncio.sleep(0.05)
    listener.stop()

    await asyncio.wait_for(task, timeout=1)

    assert not listener.listening
