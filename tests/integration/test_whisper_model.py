"""The speech model, against real speech (T1.5).

Unit tests can prove that a language is decided correctly and that the words
stay out of the logs. They cannot prove that the engine transcribes anything:
T1.3 shipped a wake-word pipeline whose every unit test passed and which heard
nothing at all, because the tests agreed with the implementation about a buffer
that was wrong. So this suite runs the real engine over a real recording and
asserts what it produced.

It also measures, because AC1 is a number: a 5 s command transcribed within
900 ms of the capture closing. The measurement is informative rather than
portable — the machine this runs on is not the reference laptop (T0.9) — so the
assertion is deliberately loose and the figure is printed.

Install the model with `python scripts/fetch_models.py`, and the recording with
`python scripts/fetch_models.py hey_mycroft_clip`. Both are absent in CI, which
is why the whole module skips.
"""

from __future__ import annotations

import asyncio
import time
import wave
from collections.abc import Callable
from pathlib import Path

import pytest

from scout.audio import FORMAT
from scout.stt import MODEL_FILES, FasterWhisper, Transcript, TranscriptionError, model_path
from scout.timing import BUDGETS, Stage

CLIP = "hey_mycroft_test.wav"
"""0.95 s of a person saying "hey Mycroft", 16 kHz mono: real speech, already
pinned for the wake-word tests."""

model_installed = all((model_path() / name).is_file() for name in MODEL_FILES)
clip_installed = (model_path().parent / CLIP).is_file()

pytestmark = pytest.mark.skipif(
    not model_installed,
    reason="the speech model is not installed; run python scripts/fetch_models.py",
)


def read_clip() -> bytes:
    with wave.open(str(model_path().parent / CLIP), "rb") as clip:
        assert clip.getframerate() == FORMAT.sample_rate, "the clip must be 16 kHz"
        return clip.readframes(clip.getnframes())


def silence(seconds: float) -> bytes:
    return b"\x00\x00" * int(FORMAT.sample_rate * seconds)


@pytest.fixture(scope="module")
def engine() -> FasterWhisper:
    return FasterWhisper()


# Loading


def test_the_model_loads_from_scouts_models_folder(engine: FasterWhisper) -> None:
    assert "int8" in engine.name


def test_loading_does_not_reach_the_network(tmp_path: Path) -> None:
    """`local_files_only` is the point: the engine must not fetch a model that
    `models.toml` has not pinned. An empty folder fails rather than downloads."""
    with pytest.raises(TranscriptionError):
        FasterWhisper(tmp_path / "not-a-model")


# Real speech


@pytest.mark.skipif(
    not clip_installed, reason="run python scripts/fetch_models.py hey_mycroft_clip"
)
async def test_real_speech_is_transcribed(
    engine: FasterWhisper, record_property: Callable[[str, object], None]
) -> None:
    transcript = await engine.transcribe(read_clip())

    record_property("stt_ms", round(transcript.stt_ms))
    record_property("confidence", round(transcript.confidence, 3))
    assert not transcript.is_empty, "the engine heard nothing in a recording of speech"
    assert "mycroft" in transcript.text.lower() or "microsoft" in transcript.text.lower(), (
        f"expected the spoken phrase, got {transcript.text!r}"
    )
    assert transcript.language == "en-IN"
    assert transcript.confidence > 0.3, f"confident speech scored {transcript.confidence:.2f}"
    assert transcript.stt_ms > 0


async def test_silence_is_an_empty_transcript_not_an_error(engine: FasterWhisper) -> None:
    """AC4: silence ends the turn with "I didn't catch that", not an error."""
    transcript = await engine.transcribe(silence(2.0))

    assert isinstance(transcript, Transcript)
    assert transcript.is_empty
    assert transcript.confidence == 0.0


@pytest.mark.skipif(
    not clip_installed, reason="run python scripts/fetch_models.py hey_mycroft_clip"
)
async def test_a_forced_language_is_honoured(engine: FasterWhisper) -> None:
    transcript = await engine.transcribe(read_clip(), language="en")

    assert transcript.language == "en-IN"
    assert not transcript.is_empty


# The budget


@pytest.mark.skipif(
    not clip_installed, reason="run python scripts/fetch_models.py hey_mycroft_clip"
)
async def test_five_seconds_of_audio_fits_the_transcription_budget(
    engine: FasterWhisper, record_property: Callable[[str, object], None]
) -> None:
    """AC1, measured rather than assumed.

    Five seconds of audio built from the recording and silence. The budget is
    900 ms on the reference laptop; this machine is not it, so the assertion
    allows three times the budget and the real figure is printed. A figure well
    over 900 ms here is the evidence F2 §12 asks for when choosing between the
    base and small models.
    """
    audio = silence(1.0) + read_clip() + silence(3.05)
    assert len(audio) == FORMAT.sample_rate * 2 * 5, "the clip should be five seconds"

    started = time.perf_counter()
    transcript = await engine.transcribe(audio)
    elapsed_ms = (time.perf_counter() - started) * 1000

    budget = BUDGETS[Stage.TRANSCRIBE].ceiling_ms
    record_property("five_second_stt_ms", round(elapsed_ms))
    record_property("budget_ms", budget)
    assert transcript.stt_ms == pytest.approx(elapsed_ms, rel=0.2)
    assert elapsed_ms < budget * 3, (
        f"{elapsed_ms:.0f} ms for 5 s of audio against a {budget} ms budget: "
        "too slow even allowing for a development machine"
    )


async def test_transcription_does_not_block_the_event_loop(engine: FasterWhisper) -> None:
    """The core is one asyncio loop serving IPC. A second of decoding on it
    would stop the orb animating and a cancel from being heard, so the engine
    runs in a thread — and this is what proves it.
    """
    ticks = 0

    async def tick() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.01)
            ticks += 1

    ticker = asyncio.create_task(tick())
    try:
        await engine.transcribe(silence(0.5) + b"\x01\x02" * 8000)
    finally:
        ticker.cancel()

    assert ticks > 5, f"the loop ticked {ticks} times during transcription: it was blocked"
