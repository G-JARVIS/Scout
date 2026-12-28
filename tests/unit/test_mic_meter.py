"""The microphone test in setup (T3.31): how loud it is, and nothing else kept."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from scout.audio import AudioSource, MemorySource, MicrophoneError
from scout.audio.level import PER_SECOND
from scout.audio.meter import measure

Said = list[tuple[float, bool, str | None]]


def source(seconds: float, value: int = 8000) -> MemorySource:
    shape = MemorySource([]).audio_format
    one = value.to_bytes(2, "little", signed=True) * shape.frame_samples
    return MemorySource([one] * int(seconds * 1000 / shape.frame_ms))


async def heard(
    opens: Callable[[], AudioSource], *, muted: bool = False, seconds: float = 60.0
) -> Said:
    said: Said = []

    async def tell(level: float, running: bool, problem: str | None) -> None:
        said.append((level, running, problem))

    await measure(opens, tell, muted=lambda: muted, seconds=seconds)
    return said


@pytest.mark.asyncio
async def test_it_says_how_loud_several_times_a_second_and_then_that_it_stopped() -> None:
    one = source(1.0)

    *levels, last = await heard(lambda: one)

    assert PER_SECOND / 2 <= len(levels) <= PER_SECOND
    assert all(0 < level <= 1 and running for level, running, _ in levels)
    assert last == (0.0, False, None)
    assert one.closed


@pytest.mark.asyncio
async def test_it_stops_by_itself() -> None:
    one = source(10.0)

    said = await heard(lambda: one, seconds=1.0)

    assert len(said) <= PER_SECOND + 1
    assert one.closed


@pytest.mark.asyncio
async def test_a_muted_microphone_is_never_opened() -> None:
    def opens() -> AudioSource:
        raise AssertionError("opened while muted")

    ((_, running, problem),) = await heard(opens, muted=True)

    assert not running
    assert "muted" in str(problem)


@pytest.mark.asyncio
async def test_a_microphone_that_will_not_open_is_said() -> None:
    def opens() -> AudioSource:
        raise MicrophoneError("in use")

    ((_, running, problem),) = await heard(opens)

    assert not running
    assert "microphone" in str(problem)
