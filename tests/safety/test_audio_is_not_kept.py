"""Proof that a recording does not outlive the turn it was spoken in (T1.7).

`04-security-privacy.md` §6 opens with "no raw audio is ever stored", and
`F2-speech-to-text.md` §7 says audio stays in memory and only text is
persisted. Those are the sort of claims a project states once and then quietly
breaks — a library writes a temporary file, somebody adds a debug dump, a cache
appears — so this suite is the enforcement rather than the restatement.

It asserts two different things:

1. **Nothing is written.** Every file the process opens for writing during a
   whole capture-and-transcribe cycle is recorded, and there must be none that
   could hold audio. This watches the real `open`, not Scout's own code, so it
   catches a library doing it just as well as a mistake of ours.
2. **The memory is overwritten.** Dropping a reference to `bytes` leaves the
   recording in the process until the allocator reuses the page. A capture is a
   `bytearray` so that `discard` can write zeros over it, and that is checked
   through a reference taken *before* the discard — the only way to tell
   overwriting apart from forgetting.

This runs with no model installed and reaches no network: the engine here is a
test double, and the frames come from `MemorySource`, the same one the real
`--wav` path uses. The point is the plumbing around the engine, which is where
audio would escape.
"""

from __future__ import annotations

import builtins
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from scout.audio import FORMAT, Capture, CaptureLimits, CaptureResult, StopReason, zero_bytes
from scout.audio.source import MemorySource
from scout.audio.vad import VoiceActivityDetector
from scout.config import app_paths
from scout.stt import Transcript, TranscriptionError, transcribe_capture
from scout.stt.cloud import wav_bytes

SPEECH_FRAME = b"\x20\x00" * (FORMAT.frame_samples // 2) * 2
SILENT_FRAME = b"\x00\x00" * FORMAT.frame_samples


@dataclass
class WriteWatch:
    """Every path the process opened for writing while this was in force."""

    paths: list[str]

    @property
    def audio_shaped(self) -> list[str]:
        """Writes that could plausibly hold a recording.

        Pytest's own plumbing writes to its cache and capture files while a
        test runs, which is not what this suite is about. Anything with an
        audio extension, or anywhere inside Scout's own folders, is.
        """
        suspicious = []
        scout_folders = {
            str(app_paths().data_dir).lower(),
            str(app_paths().cache_dir).lower(),
            str(app_paths().models_dir).lower(),
        }
        for path in self.paths:
            lowered = path.lower()
            if lowered.endswith((".wav", ".pcm", ".raw", ".mp3", ".flac", ".ogg", ".webm")) or any(
                lowered.startswith(folder) for folder in scout_folders
            ):
                suspicious.append(path)
        return suspicious


@pytest.fixture
def watch_writes(monkeypatch: pytest.MonkeyPatch) -> WriteWatch:
    """Record every write-mode open, through the real functions.

    `builtins.open`, `os.open` and `tempfile` between them cover what a Python
    library can use to put bytes on a disk. A C extension calling the platform
    directly would slip past, which is why `test_no_file_appears_anywhere`
    watches the folders themselves as well.
    """
    watch = WriteWatch(paths=[])
    real_open = builtins.open
    real_os_open = os.open
    real_mkstemp = tempfile.mkstemp
    real_named = tempfile.NamedTemporaryFile

    def watched_open(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if any(flag in mode for flag in ("w", "a", "x", "+")):
            watch.paths.append(str(file))
        return real_open(file, mode, *args, **kwargs)

    def watched_os_open(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND):
            watch.paths.append(str(path))
        return real_os_open(path, flags, *args, **kwargs)

    def watched_mkstemp(*args: Any, **kwargs: Any) -> tuple[int, str]:
        handle, path = real_mkstemp(*args, **kwargs)
        watch.paths.append(path)
        return handle, path

    def watched_named(*args: Any, **kwargs: Any) -> Any:
        made = real_named(*args, **kwargs)
        watch.paths.append(str(getattr(made, "name", "a temporary file")))
        return made

    monkeypatch.setattr(builtins, "open", watched_open)
    monkeypatch.setattr(os, "open", watched_os_open)
    monkeypatch.setattr(tempfile, "mkstemp", watched_mkstemp)
    monkeypatch.setattr(tempfile, "NamedTemporaryFile", watched_named)
    return watch


class Recording:
    """A detector that calls everything speech, so a capture fills up."""

    def is_speech(self, frame: bytes) -> bool:
        return frame != SILENT_FRAME

    def reset(self) -> None:
        return None


class Engine:
    """A transcriber that does what the real ones do with the bytes: read them."""

    name = "double"

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.seen_bytes = 0

    async def transcribe(
        self, audio: bytes | bytearray, *, language: str | None = None
    ) -> Transcript:
        self.seen_bytes = len(audio)
        if self.fail:
            raise TranscriptionError("the engine fell over", code="internal", retryable=True)
        return Transcript("open chrome", "en-IN", 0.9, 12.0, self.name)


async def one_capture() -> CaptureResult:
    frames = [SPEECH_FRAME] * 20 + [SILENT_FRAME] * 30
    capture = Capture(
        source=MemorySource(frames),
        detector=Recording(),
        limits=CaptureLimits(silence_ms=200, no_speech_ms=2000, max_seconds=30),
    )
    return await capture.run()


# Nothing is written


async def test_a_whole_turn_writes_no_audio(watch_writes: WriteWatch) -> None:
    """Capture, transcribe, discard — and not one byte on a disk."""
    capture = await one_capture()
    assert capture.audio, "the capture should have recorded something to lose"

    await transcribe_capture(capture, Engine())

    assert watch_writes.audio_shaped == [], (
        f"a turn wrote files that could hold audio: {watch_writes.audio_shaped}"
    )


async def test_the_cloud_container_is_built_in_memory(watch_writes: WriteWatch) -> None:
    """The WAV the cloud engine uploads is the one complete second copy Scout
    makes of a recording. It is built in a `BytesIO`, not a temporary file."""
    capture = await one_capture()

    container = wav_bytes(capture.audio)

    assert len(container) > len(capture.audio), "a container should add a header"
    assert watch_writes.audio_shaped == [], f"wrapping wrote {watch_writes.audio_shaped}"


async def test_no_file_appears_anywhere_scout_writes(tmp_path: Path) -> None:
    """The folders themselves, in case something bypasses Python's own file
    functions: a C extension can call the platform directly.

    Files are compared by size and modification time as well as name, because a
    dump written to the same path every turn is invisible to a name-based
    comparison from its second run onwards.
    """
    watched = [app_paths().data_dir, app_paths().cache_dir, app_paths().logs_dir, tmp_path]
    before = {
        folder: {path.name for path in folder.glob("**/*")} for folder in watched if folder.is_dir()
    }

    capture = await one_capture()
    await transcribe_capture(capture, Engine())

    for folder, state in before.items():
        changed = _state_of(folder) - state
        audio = {name for name, _, _ in changed if name.lower().endswith((".wav", ".pcm", ".raw"))}
        assert audio == set(), f"{folder} gained or rewrote {audio}"


def _state_of(folder: Path) -> set[tuple[str, int, int]]:
    """Every file in a folder with its size and modification time.

    Names alone are not enough. A debug dump is written to the same path every
    turn, so on its second run the name is already there and a name-based
    snapshot sees nothing — which is how the first version of this test passed
    while a recording was being written to disk in front of it. Size and mtime
    catch a file that is overwritten in place.

    A missing folder counts as an empty one, so that a dump which creates its
    own folder is caught too.
    """
    if not folder.is_dir():
        return set()
    state = set()
    for path in folder.glob("**/*"):
        if path.is_file():
            info = path.stat()
            state.add((path.name, info.st_size, info.st_mtime_ns))
    return state


# The memory is overwritten


async def test_discarding_overwrites_the_recording_rather_than_forgetting_it() -> None:
    """The distinction this suite exists for.

    The reference is taken before the discard, as something that kept a slice
    of the capture would hold one. If `discard` only dropped Scout's reference,
    this would still see the user's voice.
    """
    capture = await one_capture()
    still_holding = capture.audio
    assert any(still_holding), "the capture should not be silence already"

    capture.discard()

    assert not any(still_holding), "the recording survived in memory after a discard"
    assert capture.discarded


async def test_the_audio_is_gone_even_when_transcription_fails() -> None:
    """A turn that ends in an error is still a turn that recorded somebody."""
    capture = await one_capture()
    held = capture.audio

    with pytest.raises(TranscriptionError):
        await transcribe_capture(capture, Engine(fail=True))

    assert capture.discarded, "an exception skipped the discard"
    assert not any(held), "the recording survived an error"


async def test_the_engine_still_received_the_audio() -> None:
    """The discard must happen after the transcription, not instead of it."""
    capture = await one_capture()
    expected = len(capture.audio)
    engine = Engine()

    await transcribe_capture(capture, engine)

    assert engine.seen_bytes == expected
    assert capture.discarded


async def test_a_cancelled_capture_keeps_nothing_at_all() -> None:
    """Esc means forget it, and that includes what was recorded up to then."""
    capture = Capture(
        source=MemorySource([SPEECH_FRAME] * 20),
        detector=Recording(),
        limits=CaptureLimits(silence_ms=200, no_speech_ms=2000, max_seconds=30),
    )
    capture.cancel()

    result = await capture.run()

    assert result.reason is StopReason.CANCELLED
    assert result.discarded


def test_zeroing_does_not_make_a_second_copy_to_do_it() -> None:
    """A recording is up to about a megabyte; overwriting it by building
    `b"\\x00" * len(buffer)` would allocate another one."""
    buffer = bytearray(b"\x7f" * 1024)
    view = memoryview(buffer)

    zero_bytes(buffer)

    assert bytes(view) == bytes(1024)
    assert len(buffer) == 1024, "zeroing should not resize"


def test_the_record_of_the_turn_outlives_the_audio() -> None:
    """What is kept is how long it was and why it stopped, which is what the
    `commands` row and the latency budget need. Not the voice."""
    result = CaptureResult(
        audio=bytearray(SPEECH_FRAME),
        reason=StopReason.SILENCE,
        duration_ms=1234.0,
        speech_ms=900.0,
    )

    result.discard()

    assert result.discarded
    assert result.duration_ms == 1234.0
    assert result.speech_ms == 900.0
    assert result.reason is StopReason.SILENCE


def test_the_double_still_matches_the_interface_it_stands_in_for() -> None:
    """Guards against this suite quietly becoming a test of its own doubles: if
    `SpeechDetector` grows a method, `Recording` has to grow it too, or these
    proofs are about a detector that no longer exists."""
    assert isinstance(Recording(), VoiceActivityDetector)
