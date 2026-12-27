"""How loud a sound is, as one number for the orb to follow (T3.33).

The number is all that leaves the core: from it nobody can tell a word, a voice or
a language. It is sent while the user is being recorded and while Scout speaks, and
at no other time, so a Scout that waits for its wake word says nothing about the room.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, Final

import numpy as np
import numpy.typing as npt

__all__ = ["PER_SECOND", "follow", "loudness", "loudness_of_pcm"]

QUIETEST_DB: Final = -55.0
"""A quiet room through a laptop's microphone. Nothing below it is drawn."""

LOUDEST_DB: Final = -10.0
"""Somebody close to the microphone and not whispering."""

PER_SECOND: Final = 20
"""How often the orb is told. It draws the frames in between by itself."""


def loudness(samples: npt.NDArray[np.floating[Any]]) -> float:
    """From 0 to 1 on the ear's scale, for samples from -1 to 1."""
    if samples.size == 0:
        return 0.0
    mean_square = float(np.mean(np.square(samples, dtype=np.float64)))
    if mean_square <= 0.0:
        return 0.0
    decibels = 10.0 * float(np.log10(mean_square))
    return min(1.0, max(0.0, (decibels - QUIETEST_DB) / (LOUDEST_DB - QUIETEST_DB)))


def loudness_of_pcm(frame: bytes) -> float:
    """The same for a frame from the microphone, which is 16-bit integers."""
    return loudness(np.frombuffer(frame, dtype="<i2").astype(np.float32) / 32768.0)


async def follow(read: Callable[[], float], tell: Callable[[float], Awaitable[None]]) -> None:
    """Say how loud it is, `PER_SECOND` times a second, until cancelled."""
    while True:
        await asyncio.sleep(1 / PER_SECOND)
        await tell(round(read(), 2))
