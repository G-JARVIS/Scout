"""The microphone test in setup (T3.31).

It answers one question, whether Scout can hear the user, before there is a speech
model to hear them with. Each frame is measured and dropped: nothing is kept.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Final

from scout.audio.level import PER_SECOND, loudness_of_pcm
from scout.audio.source import AudioSource, MicrophoneError
from scout.log import get_logger

__all__ = ["LONGEST_S", "measure"]

log = get_logger(__name__)

LONGEST_S: Final = 20.0
"""A test nobody stops still closes the microphone."""

MUTED: Final = "The microphone is muted. Unmute it from the tray and try again."
UNHEARD: Final = "Scout could not hear the microphone. Check that Windows lets desktop apps use it."

#: How loud, whether it is still listening, and why not.
Tell = Callable[[float, bool, str | None], Awaitable[None]]


async def measure(
    open_source: Callable[[], AudioSource],
    tell: Tell,
    *,
    muted: Callable[[], bool],
    seconds: float = LONGEST_S,
) -> None:
    """Say how loud the microphone is until told to stop, or for `seconds`.

    Cancelling it closes the microphone and says nothing more: whoever cancels
    knows that it stopped.
    """
    if muted():
        await tell(0.0, False, MUTED)
        return
    problem = None
    try:
        # A device that stops sending frames would otherwise hold this open.
        async with asyncio.timeout(seconds + 2), open_source() as source:
            frame_ms = source.audio_format.frame_ms
            per_tick = max(1, round(1000 / PER_SECOND / frame_ms))
            loudest = 0.0
            count = 0
            async for frame in source.frames():
                if muted():
                    problem = MUTED
                    break
                loudest = max(loudest, loudness_of_pcm(frame))
                count += 1
                if count % per_tick == 0:
                    await tell(round(loudest, 2), True, None)
                    loudest = 0.0
                if count * frame_ms >= seconds * 1000:
                    break
    except (MicrophoneError, TimeoutError) as error:
        log.warning("mic_test.failed", problem=error)
        problem = UNHEARD
    await tell(0.0, False, problem)
