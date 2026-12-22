"""Where frames come from (T1.2).

The microphone is behind a protocol for the same reason the detector is: the
capture rules — 0.8 s of silence, 30 s hard limit — are logic, and logic that
can only be tested with real hardware is logic that stops being tested. CI has
no microphone at all.

`MicrophoneSource` is the real one. It opens the device when the capture starts
and closes it when the capture ends: Scout does not hold the microphone open
between commands, because an open microphone is a claim about what is being
recorded, and the claim here is "nothing, until you ask".
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from types import TracebackType
from typing import TYPE_CHECKING, Protocol, Self, runtime_checkable

from scout.audio.format import FORMAT, AudioFormat
from scout.log import get_logger

if TYPE_CHECKING:  # pragma: no cover - imported for types only
    import sounddevice

__all__ = [
    "AudioSource",
    "MemorySource",
    "MicrophoneError",
    "MicrophoneSource",
]

log = get_logger(__name__)

# Frames are dropped rather than queued without limit if the consumer falls
# behind: two seconds of backlog means something is wrong, and holding more of
# the user's audio in memory is not the way to fix it.
QUEUE_FRAMES = 64


class MicrophoneError(Exception):
    """The microphone could not be opened or read."""


@runtime_checkable
class AudioSource(Protocol):
    """An async iterator of fixed-size PCM frames."""

    @property
    def audio_format(self) -> AudioFormat: ...

    async def __aenter__(self) -> Self: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...

    def frames(self) -> AsyncIterator[bytes]: ...


class MemorySource:
    """Plays a fixed list of frames. For tests and for recorded clips (T1.8)."""

    def __init__(self, frames: Sequence[bytes], *, audio_format: AudioFormat = FORMAT) -> None:
        self._frames = list(frames)
        self._format = audio_format
        self.closed = False

    @property
    def audio_format(self) -> AudioFormat:
        return self._format

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.closed = True

    async def frames(self) -> AsyncIterator[bytes]:
        for frame in self._frames:
            yield frame
            # Let the loop run between frames so a cancel or a stop request is
            # seen at a frame boundary, exactly as it would be with a device.
            await asyncio.sleep(0)


class MicrophoneSource:
    """The default input device, read through PortAudio.

    PortAudio calls back on its own thread, so frames cross into asyncio through
    a queue and `call_soon_threadsafe`. Nothing heavier than a put happens on
    that thread: a slow callback is a glitch in the recording.
    """

    def __init__(
        self, *, audio_format: AudioFormat = FORMAT, device: int | str | None = None
    ) -> None:
        self._format = audio_format
        self._device = device
        self._queue: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=QUEUE_FRAMES)
        self._stream: sounddevice.RawInputStream | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._dropped = 0

    @property
    def audio_format(self) -> AudioFormat:
        return self._format

    @property
    def dropped_frames(self) -> int:
        """Frames thrown away because the consumer fell behind."""
        return self._dropped

    def _on_audio(self, data: bytes, _frames: int, _time: object, status: object) -> None:
        if status:  # pragma: no cover - device warnings are hardware-specific
            log.debug("microphone.status", status=str(status))
        if self._loop is None:
            return
        self._loop.call_soon_threadsafe(self._offer, bytes(data))

    def _offer(self, frame: bytes) -> None:
        try:
            self._queue.put_nowait(frame)
        except asyncio.QueueFull:
            self._dropped += 1

    async def __aenter__(self) -> Self:
        try:
            import sounddevice as sd  # noqa: PLC0415 - imported late so tests need no PortAudio
        except (ImportError, OSError) as exc:
            raise MicrophoneError("the audio backend is unavailable") from exc

        self._loop = asyncio.get_running_loop()
        try:
            self._stream = sd.RawInputStream(
                samplerate=self._format.sample_rate,
                channels=self._format.channels,
                dtype="int16",
                blocksize=self._format.frame_samples,
                device=self._device,
                callback=self._on_audio,
            )
            self._stream.start()
        except Exception as exc:
            raise MicrophoneError("the microphone could not be opened") from exc

        log.debug("microphone.opened", sample_rate=self._format.sample_rate)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        stream = self._stream
        self._stream = None
        if stream is not None:
            stream.stop()
            stream.close()
        await self._queue.put(None)
        log.debug("microphone.closed", dropped_frames=self._dropped)

    async def frames(self) -> AsyncIterator[bytes]:
        while True:
            frame = await self._queue.get()
            if frame is None:
                return
            yield frame
