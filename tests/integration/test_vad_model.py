"""The real Silero model, when it is installed (T1.2).

The unit tests use a scripted detector so they run anywhere. These run the
downloaded model, and are skipped where it is absent — CI has no model, and a
test that quietly downloads 2.3 MB is not a test. Install it with
`python scripts/fetch_models.py` and they run.

What is checked is the behaviour the capture loop leans on: silence is not
speech, voiced sound is, and a frame of the wrong size is refused rather than
guessed at.
"""

from __future__ import annotations

import math
import random
import time

import numpy as np
import pytest

from scout.audio import FORMAT, Capture, CaptureLimits, MemorySource, StopReason, VadError
from scout.audio.vad import SileroVad, default_model_path

pytestmark = pytest.mark.skipif(
    not default_model_path().is_file(),
    reason="the Silero model is not installed; run python scripts/fetch_models.py",
)

SPEECH_FRAMES = 20
MAX_MS_PER_FRAME = 8.0


@pytest.fixture
def detector() -> SileroVad:
    return SileroVad()


def to_frame(samples: np.typing.NDArray[np.float32]) -> bytes:
    return (np.clip(samples, -1, 1) * 32767).astype(np.int16).tobytes()


def voiced_frame(index: int, rng: random.Random) -> bytes:
    """A crude vowel: a 120 Hz pulse train under two formants.

    Not a recording — a recording would be a 2 MB fixture of somebody's voice in
    the repository, and this is enough to show the model answers voiced sound
    differently from silence and from noise.
    """
    start = index * FORMAT.frame_samples
    samples = []
    for position in range(start, start + FORMAT.frame_samples):
        seconds = position / FORMAT.sample_rate
        glottal = 1.0 if (position % (FORMAT.sample_rate // 120)) < 12 else 0.0
        value = glottal * 0.6
        value += (
            0.25
            * math.sin(2 * math.pi * 730 * seconds)
            * (0.5 + 0.5 * math.sin(2 * math.pi * 3 * seconds))
        )
        value += 0.15 * math.sin(2 * math.pi * 1090 * seconds)
        value += rng.uniform(-0.02, 0.02)
        samples.append(value * 0.8)
    return to_frame(np.array(samples, dtype=np.float32))


def test_silence_is_not_speech(detector: SileroVad) -> None:
    for _ in range(10):
        assert not detector.is_speech(FORMAT.silence())


def test_voiced_sound_is_speech(detector: SileroVad) -> None:
    rng = random.Random(7)
    verdicts = [detector.is_speech(voiced_frame(index, rng)) for index in range(SPEECH_FRAMES)]

    assert all(verdicts), f"only {sum(verdicts)} of {SPEECH_FRAMES} frames were called speech"


def test_white_noise_is_not_speech(detector: SileroVad) -> None:
    """Loud is not the same as spoken: an amplitude gate would fail this."""
    rng = random.Random(11)
    noise = np.array(
        [rng.uniform(-0.4, 0.4) for _ in range(FORMAT.frame_samples)], dtype=np.float32
    )

    assert not detector.is_speech(to_frame(noise))


def test_a_frame_of_the_wrong_size_is_refused(detector: SileroVad) -> None:
    with pytest.raises(VadError):
        detector.is_speech(FORMAT.silence()[:100])


def test_reset_clears_the_hidden_state(detector: SileroVad) -> None:
    """Silero carries state; two captures must not run into each other."""
    rng = random.Random(7)
    for index in range(SPEECH_FRAMES):
        detector.is_speech(voiced_frame(index, rng))

    detector.reset()

    assert not detector.is_speech(FORMAT.silence()), "state from the last capture leaked"


def test_a_frame_costs_far_less_than_it_lasts(detector: SileroVad) -> None:
    """32 ms of audio must cost well under 32 ms, or capture cannot keep up."""
    frame = FORMAT.silence()
    detector.is_speech(frame)  # the first call warms the session up

    start = time.perf_counter()
    for _ in range(50):
        detector.is_speech(frame)
    per_frame_ms = (time.perf_counter() - start) * 1000 / 50

    assert per_frame_ms < MAX_MS_PER_FRAME, f"{per_frame_ms:.2f} ms per 32 ms frame"


async def test_the_real_detector_drives_the_state_machine(detector: SileroVad) -> None:
    """Silence from start to finish ends as no speech, not as a silence stop."""
    result = await Capture(
        MemorySource([FORMAT.silence()] * 60),
        detector,
        limits=CaptureLimits(no_speech_ms=640),
    ).run()

    assert result.reason is StopReason.NO_SPEECH
    assert result.speech_ms == 0


async def test_speech_then_quiet_ends_on_silence(detector: SileroVad) -> None:
    rng = random.Random(7)
    frames = [voiced_frame(index, rng) for index in range(SPEECH_FRAMES)]
    frames += [FORMAT.silence()] * 40
    result = await Capture(MemorySource(frames), detector).run()

    assert result.reason is StopReason.SILENCE
    assert result.speech_ms > 0
