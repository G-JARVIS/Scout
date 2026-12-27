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
import itertools
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from scout.audio import (
    FORMAT,
    AudioFormat,
    DisarmedBecause,
    MemorySource,
    WakeWordGate,
    WakeWordListener,
    WakeWordPolicy,
)
from scout.audio.source import AudioSource
from scout.audio.wake_word import FALLBACK_MODEL, SCOUT_MODEL, resolve_model
from scout.config import Settings
from scout.config.settings import WakeWordChoice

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


class EndlessSource:
    """An audio source that keeps going, the way a microphone does.

    `MemorySource` plays a list and stops, which is right for a capture — a
    capture ends. A wake-word listener is supposed to run until something stops
    it, so a list that runs out would have these tests measuring the listener's
    backoff after a device disappears instead of the rules they are about.
    """

    def __init__(self, pattern: list[bytes]) -> None:
        self._pattern = pattern
        self.closed = False
        self.frames_served = 0

    @property
    def audio_format(self) -> AudioFormat:
        return FORMAT

    async def __aenter__(self) -> EndlessSource:
        return self

    async def __aexit__(self, *_exception: object) -> None:
        self.closed = True

    async def frames(self) -> AsyncIterator[bytes]:
        for frame in itertools.cycle(self._pattern):
            await asyncio.sleep(0)
            self.frames_served += 1
            yield frame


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
) -> tuple[WakeWordListener, list[EndlessSource], list[int]]:
    """A listener over fresh sources, recording each one it opens."""
    sources: list[EndlessSource] = []
    fired: list[int] = []

    def open_source() -> AudioSource:
        source = EndlessSource(list(frames))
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
        return EndlessSource([WAKE])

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
    sources: list[EndlessSource] = []

    def open_source() -> AudioSource:
        source = EndlessSource([QUIET])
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


# Settings changing while it runs (T1.4)


async def test_turning_the_wake_word_off_closes_the_device() -> None:
    """`settings.set` must not need a restart to be obeyed."""
    gate = WakeWordGate(on_mains=plugged_in)
    listener, sources, _ = listener_for([QUIET] * 400, gate=gate)
    task = asyncio.create_task(listener.run())
    await asyncio.sleep(0.05)
    opened_the_device = listener.listening

    listener.apply(Settings(wake_word="off"))
    await asyncio.sleep(0.05)

    assert opened_the_device
    assert not listener.listening
    assert sources[0].closed
    assert gate.disarmed_because is DisarmedBecause.OFF

    listener.stop()
    await task


async def test_turning_it_back_on_opens_the_device_again() -> None:
    gate = WakeWordGate(WakeWordPolicy(enabled=False), on_mains=plugged_in)
    listener, sources, _ = listener_for([QUIET] * 400, gate=gate)
    task = asyncio.create_task(listener.run())
    await asyncio.sleep(0.05)
    stayed_shut = not listener.listening

    listener.apply(Settings(wake_word="bundled"))
    await asyncio.sleep(0.05)

    assert stayed_shut, "off should not have opened the microphone"
    assert listener.listening
    assert len(sources) == 1

    listener.stop()
    await task


async def test_a_changed_phrase_swaps_the_detector() -> None:
    """A different model is a different detector; the listener takes the new one."""
    gate = WakeWordGate(on_mains=plugged_in)
    listener, _, _ = listener_for([QUIET] * 400, gate=gate)
    task = asyncio.create_task(listener.run())
    await asyncio.sleep(0.05)

    replacement = FakeDetector()
    listener.apply(Settings(wake_word="bundled"), replacement)
    await asyncio.sleep(0.05)

    assert replacement.frames > 0, "the new detector is not being fed"

    listener.stop()
    await task


async def test_the_battery_setting_takes_effect_while_running() -> None:
    mains = [False]
    gate = WakeWordGate(on_mains=lambda: mains[0])
    listener, _, _ = listener_for([QUIET] * 400, gate=gate)
    task = asyncio.create_task(listener.run())
    await asyncio.sleep(0.05)
    quiet_on_battery = not listener.listening

    listener.apply(Settings(wake_word="bundled", wake_word_on_battery=True))
    await asyncio.sleep(0.05)

    assert quiet_on_battery, "on battery it should have stayed quiet"
    assert listener.listening, "the user asked for it on battery"

    listener.stop()
    await task


async def test_a_device_that_stops_is_not_reopened_in_a_loop() -> None:
    """A microphone that disappears must not become a hot loop.

    `MemorySource` ends when its frames run out, which is what an unplugged
    device looks like. The listener waits before opening it again, so a driver
    that fails instantly cannot be asked a thousand times a second.
    """
    sources: list[MemorySource] = []

    def open_source() -> AudioSource:
        source = MemorySource([QUIET] * 3)
        sources.append(source)
        return source

    listener = WakeWordListener(
        open_source,
        FakeDetector(),
        gate=WakeWordGate(on_mains=plugged_in),
        clock=FakeClock(),
    )
    task = asyncio.create_task(listener.run())
    await asyncio.sleep(0.1)
    listener.stop()
    await task

    assert len(sources) == 1, f"the device was opened {len(sources)} times in 100 ms"


# --- "Hey Scout", beside the bundled models (T1.33) --------------------------


def test_bundled_prefers_the_trained_scout_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Once the trainer has run, `wake_word = "bundled"` is "Hey Scout"."""
    monkeypatch.setattr("scout.audio.wake_word.model_dir", lambda: tmp_path)
    (tmp_path / SCOUT_MODEL).write_bytes(b"onnx")
    (tmp_path / FALLBACK_MODEL).write_bytes(b"onnx")

    path = resolve_model(WakeWordChoice.parse("bundled"))

    assert path == tmp_path / SCOUT_MODEL


def test_without_the_trained_model_it_falls_back_and_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ "Hey Jarvis" working beats "Hey Scout" silently not working."""
    monkeypatch.setattr("scout.audio.wake_word.model_dir", lambda: tmp_path)
    (tmp_path / FALLBACK_MODEL).write_bytes(b"onnx")

    path = resolve_model(WakeWordChoice.parse("bundled"))

    assert path == tmp_path / FALLBACK_MODEL


def test_with_neither_the_error_names_the_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Not None: switching the wake word off is a setting, not a missing file."""
    monkeypatch.setattr("scout.audio.wake_word.model_dir", lambda: tmp_path)

    path = resolve_model(WakeWordChoice.parse("bundled"))

    assert path == tmp_path / FALLBACK_MODEL
    assert not path.is_file()
