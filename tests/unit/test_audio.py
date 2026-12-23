"""Tests for capture and voice detection (T1.2).

The rules under test are the architecture's: 0.8 s of silence stops a capture,
30 s is a hard limit, and nothing is recorded before a trigger. They are tested
with an in-memory source and a scripted detector, so the suite needs no
microphone, no model and no download — CI has none of the three, and a rule that
is only tested by hand is a rule that drifts.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
import structlog

from scout.audio import (
    FORMAT,
    Capture,
    CaptureLimits,
    CaptureResult,
    MemorySource,
    MutedError,
    StopReason,
    VadError,
)
from scout.audio.vad import SileroVad

SPEECH = b"\x10\x27" * FORMAT.frame_samples  # a frame the fake detector calls speech
QUIET = FORMAT.silence()


class ScriptedVad:
    """Calls a frame speech if it is not digital silence."""

    def __init__(self) -> None:
        self.resets = 0

    def is_speech(self, frame: bytes) -> bool:
        return frame != QUIET

    def reset(self) -> None:
        self.resets += 1


def frames(pattern: str) -> list[bytes]:
    """`"ss.."` is two speech frames then two silent ones."""
    return [SPEECH if character == "s" else QUIET for character in pattern]


def capture_of(pattern: str, **kwargs: object) -> Capture:
    limits = kwargs.pop("limits", None)
    return Capture(
        MemorySource(frames(pattern)),
        ScriptedVad(),
        limits=limits,  # type: ignore[arg-type]
        **kwargs,  # type: ignore[arg-type]
    )


# The format


def test_the_format_is_what_the_models_expect() -> None:
    assert FORMAT.sample_rate == 16_000
    assert FORMAT.channels == 1
    assert FORMAT.frame_samples == 512
    assert FORMAT.frame_bytes == 1024
    assert FORMAT.frame_ms == 32


def test_duration_is_derived_from_the_bytes() -> None:
    one_second = bytes(16_000 * 2)

    assert FORMAT.duration_ms(one_second) == 1000


# Stopping


async def test_silence_after_speech_stops_the_capture() -> None:
    """0.8 s is 25 frames of 32 ms; the 26th silent frame ends it."""
    result = await capture_of("s" + "." * 40).run()

    assert result.reason is StopReason.SILENCE
    assert result.has_speech


async def test_silence_shorter_than_the_limit_does_not_stop_it() -> None:
    # 20 silent frames is 640 ms, under the 800 ms rule.
    result = await capture_of("s" + "." * 20 + "s").run()

    assert result.reason is not StopReason.SILENCE


async def test_silence_before_any_speech_is_not_the_silence_rule() -> None:
    """A user who pauses to think has not finished speaking."""
    result = await capture_of("." * 30 + "s" + "." * 30).run()

    assert result.reason is StopReason.SILENCE
    assert result.speech_ms > 0


async def test_a_capture_with_nothing_said_ends_as_no_speech() -> None:
    limits = CaptureLimits(no_speech_ms=320)  # ten frames
    result = await capture_of("." * 40, limits=limits).run()

    assert result.reason is StopReason.NO_SPEECH
    assert not result.has_speech


async def test_the_hard_limit_ends_a_capture_that_never_pauses() -> None:
    limits = CaptureLimits(max_seconds=1)  # 16 000 samples, about 31 frames
    result = await capture_of("s" * 100, limits=limits).run()

    assert result.reason is StopReason.LIMIT
    assert result.duration_ms <= 1000 + FORMAT.frame_ms


async def test_the_hard_limit_is_counted_in_samples_not_clock_time() -> None:
    """Load on the laptop must not change where 30 s falls."""
    limits = CaptureLimits(max_seconds=1)
    result = await capture_of("s" * 100, limits=limits).run()

    assert result.duration_ms == pytest.approx(1000, abs=FORMAT.frame_ms)


async def test_a_released_trigger_stops_the_capture_and_keeps_the_audio() -> None:
    capture = capture_of("s" * 100)
    task = asyncio.create_task(capture.run())
    await asyncio.sleep(0)
    capture.request_stop()
    result = await task

    assert result.reason is StopReason.REQUESTED
    assert result.audio


async def test_a_cancelled_capture_keeps_nothing() -> None:
    """Escape means forget it, not keep it quietly."""
    capture = capture_of("s" * 100)
    task = asyncio.create_task(capture.run())
    await asyncio.sleep(0)
    capture.cancel()
    result = await task

    assert result.reason is StopReason.CANCELLED
    assert result.audio == b""


async def test_a_source_that_ends_closes_the_capture() -> None:
    result = await capture_of("ss").run()

    assert result.reason is StopReason.SOURCE_ENDED


# Refusals


async def test_a_muted_microphone_is_never_opened() -> None:
    source = MemorySource(frames("sss"))
    capture = Capture(source, ScriptedVad(), muted=True)

    with pytest.raises(MutedError):
        await capture.run()

    assert not source.closed, "a muted capture must not even enter the source"


async def test_a_capture_runs_once() -> None:
    capture = capture_of("ss")
    await capture.run()

    with pytest.raises(RuntimeError, match="runs once"):
        await capture.run()


def test_limits_must_be_positive() -> None:
    for bad in ({"silence_ms": 0}, {"max_seconds": -1}, {"no_speech_ms": 0}):
        with pytest.raises(ValueError, match="positive"):
            CaptureLimits(**bad)


# The result


async def test_the_detector_is_reset_for_each_capture() -> None:
    """Silero carries state; a second capture must not start mid-utterance."""
    detector = ScriptedVad()
    await Capture(MemorySource(frames("ss")), detector).run()

    assert detector.resets == 1


async def test_the_source_is_closed_when_the_capture_ends() -> None:
    source = MemorySource(frames("ss"))
    await Capture(source, ScriptedVad()).run()

    assert source.closed


async def test_the_result_counts_only_the_speech_frames() -> None:
    result = await capture_of("sss" + "." * 30).run()

    assert result.speech_ms == pytest.approx(3 * FORMAT.frame_ms)


def test_discarding_keeps_the_record_and_drops_the_audio() -> None:
    result = CaptureResult(
        audio=bytearray(SPEECH), reason=StopReason.SILENCE, duration_ms=32, speech_ms=32
    )
    result.discard()

    assert result.audio == b""
    assert result.discarded
    assert result.duration_ms == 32
    assert result.reason is StopReason.SILENCE


async def test_capture_logs_no_audio() -> None:
    """Raw audio is never logged at any level (`04-security-privacy.md` §7)."""
    with structlog.testing.capture_logs() as logs:
        await capture_of("s" + "." * 30).run()

    for entry in logs:
        assert repr(SPEECH) not in repr(entry)
        assert set(entry) <= {
            "event",
            "reason",
            "duration_ms",
            "speech_ms",
            "dropped_frames",
            "log_level",
            "module",
        }


# The detector itself


def test_the_detector_refuses_to_load_a_missing_model(tmp_path: Path) -> None:
    with pytest.raises(VadError, match="fetch_models"):
        SileroVad(tmp_path / "silero_vad.onnx")
