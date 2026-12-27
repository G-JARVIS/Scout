"""Tests for the transcription interface and the local adapter (T1.5).

The engine itself is exercised in `tests/integration/test_whisper_model.py`,
against a real recording. What is tested here is everything around it, which is
where the rules live: how a language is decided, how a confidence is derived,
what happens to silence, and — the one that matters most — that the words never
reach a log line above DEBUG.
"""

from __future__ import annotations

import logging
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from scout.audio import FORMAT
from scout.config import Settings
from scout.log import configure_logging, get_logger
from scout.stt import (
    DEFAULT_SIZE,
    HINGLISH_HINT,
    MODEL_FILES,
    MODEL_SIZES,
    FasterWhisper,
    Segment,
    Transcriber,
    Transcript,
    TranscriptionError,
    confidence_of,
    engine_code,
    engine_language,
    hint_for,
    language_of,
    model_dir_name,
    model_path,
    transcriber_for,
)


def segment(
    text: str = "open chrome",
    *,
    start: float = 0.0,
    end: float = 1.0,
    avg_logprob: float = -0.2,
    no_speech_prob: float = 0.0,
) -> Segment:
    return Segment(
        text=text,
        start=start,
        end=end,
        avg_logprob=avg_logprob,
        no_speech_prob=no_speech_prob,
    )


class FakeTranscriber:
    """A transcriber for everything downstream of this module."""

    name = "fake"

    def __init__(self, transcript: Transcript | None = None) -> None:
        self.transcript = transcript or Transcript("open chrome", "en-IN", 0.9, 120.0, "fake")
        self.calls: list[tuple[int, str | None]] = []

    async def transcribe(
        self, audio: bytes | bytearray, *, language: str | None = None
    ) -> Transcript:
        self.calls.append((len(audio), language))
        return self.transcript


# The interface


def test_a_fake_satisfies_the_protocol() -> None:
    """The Protocol is runtime-checkable so the cloud engine (T1.6) and test
    doubles can be checked rather than assumed."""
    assert isinstance(FakeTranscriber(), Transcriber)


async def test_a_transcriber_is_awaited_with_the_audio() -> None:
    transcriber = FakeTranscriber()

    transcript = await transcriber.transcribe(b"\x00" * 64, language="en")

    assert transcriber.calls == [(64, "en")]
    assert transcript.text == "open chrome"


# Language


@pytest.mark.parametrize(
    ("detected", "text", "expected"),
    [
        ("en", "open chrome", "en-IN"),
        ("en", "set volume to thirty", "en-IN"),
        ("hi", "chrome kholo", "hinglish"),
        ("hi", "volume thirty kar do", "hinglish"),
        ("hi", "क्रोम खोलो", "hi-IN"),
        ("en", "क्रोम खोलो", "hi-IN"),
        ("ur", "gaana chala do", "hinglish"),
        ("ne", "kal ka kaam", "hinglish"),
        ("fr", "ouvre chrome", "en-IN"),
        ("", "", "en-IN"),
    ],
)
def test_the_language_is_decided_from_the_code_and_the_script(
    detected: str, text: str, expected: str
) -> None:
    assert language_of(detected, text) == expected


def test_devanagari_wins_over_the_engines_guess() -> None:
    """Whisper sometimes labels Hindi as English. The script does not lie."""
    assert language_of("en", "मुझे python समझाओ") == "hi-IN"


def test_hinglish_is_hindi_written_in_latin_letters() -> None:
    """The protocol has three languages and the engine has none for this one."""
    assert language_of("hi", "mujhe python decorators samjhao") == "hinglish"


def test_the_setting_maps_to_an_engine_code() -> None:
    assert engine_language(Settings(language="en")) == "en"
    assert engine_language(Settings(language="hi")) == "hi"
    assert engine_language(Settings(language="auto")) is None, "auto must let Whisper decide"
    assert engine_language(Settings(language="hinglish")) == "hinglish"


def test_hinglish_is_decoded_as_english_and_keeps_the_hint() -> None:
    """No engine has a code for it. Named, it takes half as long (F2 §10), and the
    hint is what keeps "chrome kholo" from becoming "Chrome Cola"."""
    assert engine_code("hinglish") == "en"
    assert engine_code("en") == "en"
    assert engine_code(None) is None
    assert hint_for("hinglish") == hint_for(None) is not None
    assert hint_for("en") is None


# Confidence


def test_no_segments_is_no_confidence() -> None:
    assert confidence_of([]) == 0.0


def test_a_confident_segment_scores_high() -> None:
    assert confidence_of([segment(avg_logprob=-0.1)]) > 0.85


def test_an_unsure_segment_scores_low() -> None:
    assert confidence_of([segment(avg_logprob=-2.0)]) < 0.2


def test_the_mean_is_weighted_by_how_long_each_segment_lasted() -> None:
    """Four seconds of confident speech is not cancelled by a doubtful word."""
    long_and_sure = segment(start=0, end=4, avg_logprob=-0.1)
    short_and_not = segment(start=4, end=4.2, avg_logprob=-3.0)

    weighted = confidence_of([long_and_sure, short_and_not])
    unweighted = (confidence_of([long_and_sure]) + confidence_of([short_and_not])) / 2

    assert weighted > unweighted


def test_thinking_it_heard_no_speech_pulls_the_confidence_down() -> None:
    with_speech = confidence_of([segment(no_speech_prob=0.0)])
    without = confidence_of([segment(no_speech_prob=0.9)])

    assert without < with_speech / 2


def test_confidence_stays_inside_zero_and_one() -> None:
    for logprob in (0.0, -0.001, -10.0, 5.0):
        value = confidence_of([segment(avg_logprob=logprob)])
        assert 0.0 <= value <= 1.0, logprob


# The transcript itself


def test_an_empty_transcript_knows_it() -> None:
    assert Transcript("", "en-IN", 0.0, 10.0).is_empty
    assert Transcript("   ", "en-IN", 0.0, 10.0).is_empty
    assert not Transcript("open chrome", "en-IN", 0.9, 10.0).is_empty


def test_log_fields_carry_everything_except_the_words() -> None:
    """F2 §7: INFO gets the timing, the language and the confidence. Not the words."""
    fields = Transcript("delete my files", "en-IN", 0.91, 123.4, "base").as_log_fields()

    assert "delete my files" not in repr(fields)
    assert fields["language"] == "en-IN"
    assert fields["stt_ms"] == 123.4
    assert fields["confidence"] == 0.91


def test_the_words_are_dropped_from_a_real_log_line_above_debug(tmp_path: Path) -> None:
    """AC6, through the logging the app actually configures.

    Deliberately not `structlog.testing.capture_logs`: that swaps the processor
    chain out for a recorder, so the masking never runs and the test passes
    whatever the rules say. This writes a real INFO line to a real log file with
    the real chain and then reads the file back.
    """
    configure_logging(logging.INFO, log_dir=tmp_path / "logs", force=True)
    log = get_logger("test.stt")

    transcript = Transcript("delete my files", "en-IN", 0.91, 123.4, "base")
    log.info("stt.finished", **transcript.as_log_fields())
    log.info("stt.transcript", text=transcript.text)
    log.debug("stt.transcript", text=transcript.text)

    handlers = logging.getLogger().handlers
    logging.getLogger().handlers = []
    for handler in handlers:
        handler.flush()
        handler.close()
    written = "".join(
        path.read_text(encoding="utf-8", errors="replace") for path in (tmp_path / "logs").glob("*")
    )

    assert written, "nothing was logged, so this test proved nothing"
    assert "delete my files" not in written, "the transcript reached the log file"
    assert "stt.finished" in written, "the event itself should still be logged"
    assert "123.4" in written, "the timing is allowed, and useful"


# The adapter, without a model


def test_a_missing_model_folder_names_the_files_and_the_fetcher(tmp_path: Path) -> None:
    with pytest.raises(TranscriptionError) as error:
        FasterWhisper(tmp_path / "whisper-base")

    message = str(error.value)
    assert "fetch_models" in message
    for name in MODEL_FILES:
        assert name in message, f"{name} should be listed as missing"


def test_a_half_downloaded_model_is_refused(tmp_path: Path) -> None:
    """A folder with some of the files is the state an interrupted download
    leaves behind, and it must not be mistaken for a model."""
    directory = tmp_path / "whisper-base"
    directory.mkdir()
    (directory / "config.json").write_text("{}", encoding="utf-8")

    with pytest.raises(TranscriptionError, match=r"model\.bin"):
        FasterWhisper(directory)


def test_another_sample_rate_is_refused(tmp_path: Path) -> None:
    with pytest.raises(TranscriptionError, match="16000 Hz"):
        FasterWhisper(tmp_path, audio_format=replace(FORMAT, sample_rate=8000))


def test_the_model_path_is_under_scouts_models_folder() -> None:
    assert model_path().name == "whisper-base"
    assert model_path().parent.name == "models"


def test_each_size_has_its_own_folder() -> None:
    assert model_path("small").name == "whisper-small"
    assert model_dir_name("tiny") == "whisper-tiny"


def test_a_size_whisper_does_not_have_is_refused(tmp_path: Path) -> None:
    with pytest.raises(TranscriptionError, match="not a Whisper size"):
        FasterWhisper(tmp_path, size="enormous")


def test_the_setting_decides_which_weights_are_loaded() -> None:
    """`settings.stt_model`, not a constant. The error naming the folder is how
    this test can tell which size was asked for without a model on disk."""
    with pytest.raises(TranscriptionError, match="whisper-small"):
        transcriber_for(Settings(stt_model="small"))


def test_the_default_size_is_the_one_that_is_pinned() -> None:
    assert Settings().stt_model == DEFAULT_SIZE
    assert DEFAULT_SIZE in MODEL_SIZES


# The Hinglish hint


async def test_a_capture_is_decoded_once_and_not_guessed_at(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The engine's own answer to being unsure is to try again up to five times,
    sampling: slower each time, and different words for the same recording."""
    asked: dict[str, object] = {}

    class Engine:
        def __init__(self, *_: object, **__: object) -> None:
            return None

        def transcribe(self, *_: object, **options: object) -> tuple[list[object], object]:
            asked.update(options)
            return [], SimpleNamespace(language="en")

    # Not the real module: importing it settles which maths library the rest of
    # the run gets.
    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=Engine))
    for name in MODEL_FILES:
        (tmp_path / name).write_bytes(b"x")

    await FasterWhisper(tmp_path).transcribe(b"\x01\x00" * FORMAT.frame_samples)

    assert asked["temperature"] == 0.0


async def test_a_loop_is_nothing_heard(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """On a hum or a hiss the engine can say one syllable until it runs out of
    room. That is not something the user said, whatever was said beside it."""

    def said(text: str, ratio: float) -> SimpleNamespace:
        return SimpleNamespace(
            text=text,
            start=0.0,
            end=1.0,
            avg_logprob=-0.1,
            no_speech_prob=0.1,
            compression_ratio=ratio,
        )

    class Engine:
        def __init__(self, *_: object, **__: object) -> None:
            return None

        def transcribe(self, *_: object, **__: object) -> tuple[list[object], object]:
            return [said("open chrome", 0.9), said("kha. " * 60, 17.6)], SimpleNamespace(
                language="en"
            )

    # Not the real module: importing it settles which maths library the rest of
    # the run gets.
    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=Engine))
    for name in MODEL_FILES:
        (tmp_path / name).write_bytes(b"x")

    heard = await FasterWhisper(tmp_path).transcribe(b"\x01\x00" * FORMAT.frame_samples)

    assert heard.text == "open chrome"


def test_the_hint_is_given_when_the_language_is_open() -> None:
    """T1.8 will replace the words; what matters here is that they are used."""
    assert hint_for(None) == HINGLISH_HINT
    assert "kholo" in HINGLISH_HINT


def test_the_hint_is_withheld_when_a_language_is_forced() -> None:
    """Seeding Hindi words into a decode somebody asked to be English would
    work against them."""
    assert hint_for("en") is None
    assert hint_for("hi") is None
