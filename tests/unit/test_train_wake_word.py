"""The synthetic dataset behind "Hey Scout" (T1.33).

Training itself needs `torch` and openWakeWord's extras and runs for tens of
minutes, so what is tested here is everything that decides what the model
learns: which wordings are synthesised, at which speeds, in what proportion,
and that the clips are written where the trainer looks for them.

The voice is faked. What Piper sounds like is Piper's business; what the
dataset contains is Scout's.
"""

from __future__ import annotations

import sys
import wave
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from train_wake_word import (  # noqa: E402 - after the path is set
    NEGATIVES,
    POSITIVES,
    SPEEDS,
    Clip,
    main,
    plan,
    synthesise,
)


class FakeVoice:
    """Silence of a length that depends on the speed, and a record of asks."""

    def __init__(self) -> None:
        self.said: list[tuple[str, float]] = []

    def say(self, text: str, *, speed: float) -> bytes:
        self.said.append((text, speed))
        return bytes(int(16_000 * 2 * 0.8 / speed))


def test_the_phrase_is_said_every_way_at_every_speed() -> None:
    clips = plan(len(POSITIVES) * len(SPEEDS) * 2)

    positives = {(clip.text, clip.speed) for clip in clips if clip.positive}
    assert positives == {(text, speed) for text in POSITIVES for speed in SPEEDS}


def test_positives_and_negatives_are_balanced() -> None:
    """Drowning the positives in negatives trains a model that never wakes."""
    clips = plan(400)

    positives = len([clip for clip in clips if clip.positive])
    assert positives == len(clips) - positives


def test_the_negatives_are_the_confusable_ones() -> None:
    """A random word teaches nothing: "hey scott" is what gets it wrong."""
    assert "hey scott" in NEGATIVES
    assert "boy scout" in NEGATIVES
    assert any(negative.startswith("ok scout") for negative in NEGATIVES)


def test_too_small_a_dataset_is_refused_with_the_number() -> None:
    with pytest.raises(SystemExit, match=str(len(POSITIVES) * len(SPEEDS))):
        plan(4)


def test_the_same_seed_gives_the_same_dataset() -> None:
    """A wake word is a model somebody may have to reproduce."""
    assert plan(200, seed=11) == plan(200, seed=11)
    assert plan(200, seed=11) != plan(200, seed=12)


def test_the_clips_land_where_the_trainer_looks(tmp_path: Path) -> None:
    voice = FakeVoice()
    clips = plan(200)

    counts = synthesise(clips, voice, tmp_path)

    assert counts["positive"] == 100
    assert counts["negative"] == 100
    assert len(list((tmp_path / "positive").glob("*.wav"))) == 100
    assert len(list((tmp_path / "negative").glob("*.wav"))) == 100
    assert len(voice.said) == 200


def test_every_clip_is_16_khz_mono_16_bit(tmp_path: Path) -> None:
    """The detector listens at 16 kHz; training at 22 kHz is the classic way to
    get a model that works in the lab and never wakes on a microphone."""
    synthesise([Clip(text="hey scout", speed=1.0, positive=True)], FakeVoice(), tmp_path)

    written = next((tmp_path / "positive").glob("*.wav"))
    with wave.open(str(written), "rb") as handle:
        assert handle.getframerate() == 16_000
        assert handle.getnchannels() == 1
        assert handle.getsampwidth() == 2


def test_a_clips_name_says_what_it_is() -> None:
    """The dataset is meant to be listened to, so the files say what they are."""
    clip = Clip(text="hey scout,", speed=1.25, positive=True)

    assert clip.name == "positive_hey_scout_125"


def test_check_says_what_is_missing_without_training(capsys: pytest.CaptureFixture[str]) -> None:
    """`--check` is the first thing to run, and it changes nothing."""
    code = main(["--check"])

    said = capsys.readouterr().out
    assert "models folder:" in said
    assert "trainer:" in said
    assert code in (0, 1)


def test_training_without_the_trainer_explains_rather_than_fails(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A user who runs the script bare gets the install line, not a traceback."""
    code = main(["--samples", "200"])

    said = capsys.readouterr()
    assert code == 1
    assert "openwakeword[training]" in said.out
