"""How loud a sound is, as the one number the orb follows (F1 §4.2, F4 §4.2)."""

from __future__ import annotations

import asyncio

import numpy as np
import pytest

from scout.audio import FORMAT, Capture
from scout.audio.level import PER_SECOND, follow, loudness, loudness_of_pcm
from scout.audio.source import MemorySource


def tone(peak: float, samples: int = 512) -> np.ndarray:
    return (peak * np.sin(np.linspace(0, 40 * np.pi, samples))).astype(np.float32)


def pcm(peak: float) -> bytes:
    return bytes((tone(peak) * 32767).astype("<i2").tobytes())


def test_silence_is_nothing_and_the_loudest_sound_is_everything() -> None:
    assert loudness(np.zeros(512, dtype=np.float32)) == 0.0
    assert loudness(np.zeros(0, dtype=np.float32)) == 0.0, "an empty block is silence"
    assert loudness(tone(1.0)) == 1.0


def test_a_quiet_voice_is_seen_and_a_quiet_room_is_not() -> None:
    """The ear's scale: a voice at a tenth of the range is not a tenth of the orb."""
    assert loudness(tone(0.0005)) == 0.0
    assert 0.3 < loudness(tone(0.05)) < loudness(tone(0.2)) < 1.0


def test_the_microphone_s_own_format_reads_the_same() -> None:
    assert loudness_of_pcm(pcm(0.1)) == pytest.approx(loudness(tone(0.1)), abs=0.01)
    assert loudness_of_pcm(b"") == 0.0


class Talks:
    """Speech, then the silence that ends the recording."""

    def __init__(self, capture: list[Capture]) -> None:
        self.capture = capture
        self.levels: list[float] = []

    def is_speech(self, frame: bytes) -> bool:
        self.levels.append(self.capture[0].level)
        return any(frame)

    def reset(self) -> None:
        return None


async def test_a_recording_knows_how_loud_it_is_now_and_is_silent_once_over() -> None:
    held: list[Capture] = []
    talks = Talks(held)
    frames = [pcm(0.2), FORMAT.silence(), *[FORMAT.silence()] * 40]
    held.append(Capture(MemorySource(frames), talks))

    await held[0].run()

    assert talks.levels[0] > 0.5
    assert talks.levels[1] == 0.0
    assert held[0].level == 0.0


async def test_it_is_told_twenty_times_a_second_and_no_more() -> None:
    told: list[float] = []

    async def tell(level: float) -> None:
        told.append(level)

    task = asyncio.create_task(follow(lambda: 0.123456, tell))
    await asyncio.sleep(0.26)
    task.cancel()

    assert PER_SECOND == 20
    assert 2 <= len(told) <= 6
    assert set(told) == {0.12}, "two digits are more than an eye can tell apart"
