"""The real wake-word models (T1.3).

ADR 0007 runs openWakeWord's three graphs here rather than through its package,
which means the pipeline's constants are ours to get right: 1280 samples a
chunk, 76 mel frames an embedding, a step of 8, 16 embeddings a decision, and
the `mel / 10 + 2` scaling the models were trained on. Get one wrong and the
detector either never fires or fires constantly, and no unit test with a fake
detector would notice.

This is the test that notices. It runs the installed models against a real
recording of the phrase and against silence, and is skipped where the models or
the recording are absent — which includes CI.

Install both with `python scripts/fetch_models.py`; the recording comes with
`python scripts/fetch_models.py hey_mycroft_clip`.
"""

from __future__ import annotations

import wave
from dataclasses import replace
from pathlib import Path

import pytest

from scout.audio import FORMAT
from scout.audio.wake_word import (
    BUNDLED_MODEL,
    CHUNK_SAMPLES,
    EMBEDDING_WINDOW,
    FEATURE_MODELS,
    MEL_BINS,
    MEL_WINDOW,
    OpenWakeWord,
    WakeWordError,
    model_dir,
)

CLIP = "hey_mycroft_test.wav"
CLIP_MODEL = "hey_mycroft_v0.1.onnx"

features_installed = all((model_dir() / name).is_file() for name in FEATURE_MODELS)
clip_installed = (model_dir() / CLIP).is_file() and (model_dir() / CLIP_MODEL).is_file()

pytestmark = pytest.mark.skipif(
    not features_installed,
    reason="the wake-word models are not installed; run python scripts/fetch_models.py",
)


def read_clip(path: Path) -> bytes:
    with wave.open(str(path), "rb") as clip:
        assert clip.getframerate() == FORMAT.sample_rate, "the clip must be 16 kHz"
        assert clip.getnchannels() == FORMAT.channels, "the clip must be mono"
        return clip.readframes(clip.getnframes())


def frames_of(audio: bytes) -> list[bytes]:
    size = FORMAT.frame_bytes
    return [audio[start : start + size] for start in range(0, len(audio) - size, size)]


@pytest.fixture
def detector() -> OpenWakeWord:
    return OpenWakeWord()


def test_the_bundled_model_loads(detector: OpenWakeWord) -> None:
    assert detector.name == Path(BUNDLED_MODEL).stem


def test_the_pipeline_produces_scores_for_a_minute_of_silence(
    detector: OpenWakeWord,
) -> None:
    """Shapes flow all the way through: no score means a wrong constant."""
    scores = [score for _ in range(200) if (score := detector.score(FORMAT.silence())) is not None]

    assert scores, "the pipeline produced no score at all"
    assert all(0.0 <= score <= 1.0 for score in scores), "scores outside [0, 1]"


def test_silence_is_not_the_wake_word(detector: OpenWakeWord) -> None:
    for _ in range(200):
        assert not detector.is_wake_word(FORMAT.silence())


def test_the_first_score_needs_about_a_second_and_a_half(detector: OpenWakeWord) -> None:
    """The window is 16 embeddings of 80 ms each, after a 760 ms mel window."""
    audio_ms = 0.0
    while detector.score(FORMAT.silence()) is None:
        audio_ms += FORMAT.frame_ms
        assert audio_ms < 4000, "no score after four seconds of audio"

    assert 1000 <= audio_ms <= 2500, f"the first score needed {audio_ms} ms"


def test_the_buffers_stay_bounded(detector: OpenWakeWord) -> None:
    """F1 §7: the buffer holds the phrase, never a recording."""
    for _ in range(500):
        detector.score(FORMAT.silence())

    assert len(detector._pending) < CHUNK_SAMPLES * 2
    assert len(detector._mel_frames) <= MEL_WINDOW + 8
    assert len(detector._embeddings) <= EMBEDDING_WINDOW


def test_a_mel_frame_has_the_width_the_embedding_model_expects(
    detector: OpenWakeWord,
) -> None:
    detector.score(FORMAT.silence() * 3)

    assert detector._mel_frames
    assert detector._mel_frames[0].shape == (MEL_BINS,)


def test_reset_clears_everything(detector: OpenWakeWord) -> None:
    for _ in range(200):
        detector.score(FORMAT.silence())

    detector.reset()

    assert not detector._pending
    assert not detector._mel_frames
    assert not detector._embeddings


def test_a_missing_model_says_how_to_get_it() -> None:
    with pytest.raises(WakeWordError, match="fetch_models"):
        OpenWakeWord("not_a_model_that_exists.onnx")


def test_the_models_refuse_another_sample_rate() -> None:
    with pytest.raises(WakeWordError, match="16000 Hz"):
        OpenWakeWord(audio_format=replace(FORMAT, sample_rate=8000))


@pytest.mark.skipif(
    not clip_installed,
    reason="the recording is not installed; run python scripts/fetch_models.py hey_mycroft_clip",
)
def test_a_real_recording_of_the_phrase_fires() -> None:
    """The one test that proves the pipeline works, not merely that it runs.

    openWakeWord's own test recording of "Hey Mycroft", through its own
    pretrained model for that phrase. If the mel scaling, the window sizes or
    the stepping were wrong, this is where it would show.
    """
    detector = OpenWakeWord(CLIP_MODEL)
    scores = [
        score
        for frame in frames_of(read_clip(model_dir() / CLIP))
        if (score := detector.score(frame)) is not None
    ]

    assert scores, "no score for a clip that contains the phrase"
    assert max(scores) >= 0.5, f"the phrase was not heard; best score {max(scores):.3f}"


@pytest.mark.skipif(not clip_installed, reason="the recording is not installed")
def test_the_bundled_model_does_not_fire_on_another_phrase() -> None:
    """ "Hey Mycroft" is not "Hey Jarvis": a detector that fires on both is useless."""
    detector = OpenWakeWord(BUNDLED_MODEL)
    scores = [
        score
        for frame in frames_of(read_clip(model_dir() / CLIP))
        if (score := detector.score(frame)) is not None
    ]

    assert max(scores) < 0.5, f"fired on the wrong phrase; score {max(scores):.3f}"
