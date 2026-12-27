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
import subprocess
import sys
import time
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from scout.audio.format import BYTES_PER_SAMPLE, FORMAT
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
    # "Hey Mycroft" is a made-up word, and the model has rendered it as "he my
    # craft", "he micraft" and "he mic crossed" depending on the initial prompt
    # — all mishearings of a word that is not a word, and none of them wrong in
    # a way worth pinning. What is worth asserting is that real speech produced
    # several real words, which is what T1.3 proved cannot be taken for granted,
    # and that they came from the audio rather than from the prompt.
    words = transcript.text.lower().split()
    assert len(words) >= 2, f"suspiciously little text: {transcript.text!r}"
    assert not set(words) & {"chrome", "kholo", "youtube", "volume"}, (
        f"the initial prompt leaked into the transcript: {transcript.text!r}"
    )
    assert transcript.language == "en-IN"
    # Measured at 0.24 to 0.31 on this clip: low, and honestly so, because the
    # engine is unsure of a word that is not a word. What a real command scores
    # is the figure that matters, and it needs T1.8's recordings before anyone
    # reads a threshold out of it (F2 §12).
    assert 0.0 < transcript.confidence < 1.0, f"implausible: {transcript.confidence}"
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
    """AC1, measured rather than assumed — and the measurement is the output.

    The budget is 500 to 900 ms and `base` does not meet it: measured at about
    3.1 s for any command on an i5-12500H, because Whisper pads every call to a
    30 s window and the cost barely depends on how long the command was. F2 §10
    carries the table and §12 the decision it forces.

    So this asserts only that nothing is catastrophically wrong, and records
    the figure. The budget verdict belongs to `scripts/bench_stt.py` on the
    reference laptop (T1.31).
    """
    five_seconds = FORMAT.sample_rate * BYTES_PER_SAMPLE * FORMAT.channels * 5
    audio = (silence(1.0) + read_clip() + silence(4.0))[:five_seconds]
    assert len(audio) == five_seconds, "the clip should be five seconds"

    started = time.perf_counter()
    transcript = await engine.transcribe(audio)
    elapsed_ms = (time.perf_counter() - started) * 1000

    budget = BUDGETS[Stage.TRANSCRIBE].ceiling_ms
    record_property("five_second_stt_ms", round(elapsed_ms))
    record_property("budget_ms", budget)
    assert transcript.stt_ms == pytest.approx(elapsed_ms, rel=0.2)
    # Not a budget check: see the docstring. The ceiling is the "something is
    # broken" line, well past the 3 to 6 s this has measured under load.
    assert elapsed_ms < 15_000, (
        f"{elapsed_ms:.0f} ms to transcribe 5 s of audio against a {budget} ms budget: "
        "far enough past real time that something is wrong, not just busy"
    )


@pytest.mark.parametrize(
    ("label", "audio"),
    [
        ("near silence", (np.random.default_rng(7).standard_normal(16_000) * 0.001)),
        ("room hum", (np.random.default_rng(8).standard_normal(32_000) * 0.01)),
        ("a tone", 0.1 * np.sin(2 * np.pi * 220 * np.arange(32_000) / 16_000)),
    ],
)
async def test_the_hinglish_hint_is_not_echoed_when_there_is_no_speech(
    engine: FasterWhisper, label: str, audio: Any
) -> None:
    """A real Whisper failure mode, checked because T1.8 added a prompt.

    An initial prompt biases the decoder towards its own words, and on audio
    with nothing in it a decoder can emit them: "chrome kholo" from room noise
    would be a command nobody gave. Measured on this model it does not happen —
    noise and a tone both come back empty — and this is the test that notices
    if a model, a prompt or a threshold ever changes that.
    """
    pcm = (audio * 32768).astype(np.int16).tobytes()

    transcript = await engine.transcribe(pcm)

    assert transcript.is_empty, f"{label} produced {transcript.text!r}"


@pytest.mark.skipif(not clip_installed, reason="the recording is not installed")
async def test_the_same_recording_is_the_same_words_every_time(engine: FasterWhisper) -> None:
    """With the pause a real capture ends in, which is what made the engine
    doubt itself: this one came back as four different sentences (T3.35)."""
    heard = {(await engine.transcribe(read_clip() + silence(2))).text for _ in range(3)}

    assert len(heard) == 1


async def test_a_hiss_that_makes_the_engine_repeat_itself_is_nothing(
    engine: FasterWhisper,
) -> None:
    """This one does it every time: 67 times "kha", where nobody spoke."""
    hiss = np.random.default_rng(1).normal(0, 3, FORMAT.sample_rate * 3).astype(np.int16)

    assert (await engine.transcribe(hiss.tobytes())).text == ""


@pytest.mark.skipif(sys.platform != "win32", reason="asks Windows")
def test_a_loaded_engine_sets_aside_little_more_than_the_model() -> None:
    """In a process of its own, since which maths library to use is settled once.
    It is about 170 MB. With Intel's, it was over 1,000."""
    asked = (
        "import scout.__main__, psutil\n"
        "from scout.stt import FasterWhisper\n"
        "engine = FasterWhisper()\n"
        "print(psutil.Process().memory_info().private // 2**20)\n"
    )

    said = subprocess.run(  # noqa: S603 - this interpreter, and the lines above
        [sys.executable, "-c", asked], capture_output=True, text=True, timeout=60, check=True
    )

    assert int(said.stdout.split()[-1]) < 500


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
