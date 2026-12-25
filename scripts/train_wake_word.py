"""Train the custom "Hey Scout" wake word from synthetic speech (T1.33).

openWakeWord's own recipe: synthesise thousands of sayings of the phrase with
a text-to-speech voice, synthesise negatives that sound close to it, and train
a small classifier on top of openWakeWord's frozen feature models. No user has
to record anything, and no recordings leave the machine.

Why a script and not part of the core:

- Training needs `torch` and openWakeWord's training extras, which together
  are an order of magnitude larger than everything Scout ships. A user
  installing a voice assistant is not installing a training stack.
- It runs for tens of minutes and produces one 1 MB file. That is a build
  step, not a start-up step.
- The result is reviewable: the same seed, the same phrases and the same
  voices give the same model, and the dataset it was trained on is left on
  disk to be listened to.

Run it from the repository root:

    uv run --project core python scripts/train_wake_word.py --check
    uv run --project core python scripts/train_wake_word.py --samples 2000

`--check` says what is installed and what is missing without doing anything.
The model lands in Scout's models folder as `hey_scout.onnx`, beside the
downloaded ones, and `wake_word = "bundled"` then prefers it (F1 §4.2).

The phrase lists below are the part worth arguing about. Positives vary how
the phrase is actually said -- the pause, the clipped "Hey", the Indian-English
"Scout" with a fuller vowel. Negatives are what a false wake costs: words that
share the shape, and the two most likely ways to say the phrase while not
meaning it.
"""

from __future__ import annotations

import argparse
import random
import sys
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Protocol

REPOSITORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY / "core" / "src"))

from scout.audio.format import FORMAT  # noqa: E402 - after the path is set
from scout.audio.wake_word import SCOUT_MODEL, model_dir  # noqa: E402 - after the path

POSITIVES: Final = (
    "hey scout",
    "hey scout,",
    "hey, scout",
    "hey scout!",
    "hey scout.",
    "heyscout",
    "hey scowt",
)
"""The phrase, said the ways people say it. Punctuation changes the pause."""

NEGATIVES: Final = (
    "hey scott",
    "hey shout",
    "hey sprout",
    "hey scouts",
    "hey google",
    "hey siri",
    "a scout",
    "boy scout",
    "scout the area",
    "hey, can you scout for a place",
    "hey what is the scout doing",
    "ok scout",
)
"""What a false wake would cost. "Hey Scott" and "boy scout" are the ones a
small model gets wrong, and "ok scout" is here because a user who says it and
is ignored learns the phrase, which is the point."""

SPEEDS: Final = (0.85, 0.95, 1.0, 1.1, 1.25)
"""Said slowly, said quickly. Length is what the feature model sees most."""

DEFAULT_SAMPLES: Final = 1000
FRAME_RATE: Final = FORMAT.sample_rate


class Voice(Protocol):
    """Anything that turns a line into 16 kHz mono PCM.

    Piper is what Scout already ships for its replies, so it is what this uses
    by default -- a second speech engine installed only to train a wake word
    would be a second thing to pin, review and keep.
    """

    def say(self, text: str, *, speed: float) -> bytes: ...


@dataclass(frozen=True, slots=True)
class Clip:
    """One synthesised saying, and what it is."""

    text: str
    speed: float
    positive: bool

    @property
    def name(self) -> str:
        kind = "positive" if self.positive else "negative"
        spoken = self.text.replace(" ", "_").replace(",", "").replace("!", "").replace(".", "")
        return f"{kind}_{spoken}_{int(self.speed * 100)}"


def plan(samples: int, *, seed: int = 7) -> list[Clip]:
    """The clips to synthesise: half the phrase, half what it is not.

    An even split is deliberate. openWakeWord's recipe leans on many more
    negatives than positives, but those come from its own hours of recorded
    speech; here the negatives are the *confusable* ones, and drowning the
    positives in them trains a model that never wakes.
    """
    if samples < len(POSITIVES) * len(SPEEDS):
        raise SystemExit(
            f"--samples must be at least {len(POSITIVES) * len(SPEEDS)}, "
            "so that every wording is said at every speed"
        )
    rng = random.Random(seed)  # noqa: S311 - varying a dataset, not a secret
    wanted = samples // 2
    clips: list[Clip] = []
    for positive, lines in ((True, POSITIVES), (False, NEGATIVES)):
        # Round-robin rather than batch by batch, so that cutting the dataset
        # short still leaves every wording at every speed.
        pairs = [(text, speed) for text in lines for speed in SPEEDS]
        for index in range(wanted):
            text, speed = pairs[index % len(pairs)]
            clips.append(Clip(text=text, speed=speed, positive=positive))
    rng.shuffle(clips)
    return clips


def write_clip(path: Path, audio: bytes) -> None:
    """One 16-bit mono WAV, which is what the feature model reads."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(FRAME_RATE)
        handle.writeframes(audio)


def synthesise(clips: list[Clip], voice: Voice, folder: Path) -> dict[str, int]:
    """Write every clip under `folder`, and say how many of each."""
    counts = {"positive": 0, "negative": 0}
    for index, clip in enumerate(clips):
        kind = "positive" if clip.positive else "negative"
        audio = voice.say(clip.text, speed=clip.speed)
        write_clip(folder / kind / f"{index:05d}_{clip.name}.wav", audio)
        counts[kind] += 1
    return counts


class _Piper:
    """Scout's own Piper voice, down-sampled to what the detector hears.

    Piper speaks at 22.05 kHz and the wake-word models are trained at 16 kHz,
    so every clip is resampled here. Training on 22 kHz audio and listening at
    16 kHz is the classic way to get a model that works in the lab and never
    wakes on the user's microphone.
    """

    def __init__(self) -> None:
        from scout.tts.voice import PiperTts  # noqa: PLC0415 - only needed when training

        self._piper = PiperTts
        self._voices: dict[float, object] = {}

    def say(self, text: str, *, speed: float) -> bytes:
        import numpy as np  # noqa: PLC0415 - only needed when training

        voice = self._voices.get(speed)
        if voice is None:
            voice = self._piper(length_scale=1.0 / speed)
            self._voices[speed] = voice
        spoken = voice.speak(text)  # type: ignore[attr-defined]
        samples = np.asarray(spoken.samples, dtype=np.float32)
        if spoken.sample_rate != FRAME_RATE:
            wanted = int(len(samples) * FRAME_RATE / spoken.sample_rate)
            samples = np.interp(
                np.linspace(0.0, len(samples) - 1, wanted, dtype=np.float32),
                np.arange(len(samples), dtype=np.float32),
                samples,
            ).astype(np.float32)
        return (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()


def _trainer_available() -> str | None:
    """Why training cannot run, or None if it can."""
    try:
        # The training extras, which Scout deliberately does not depend on.
        import openwakeword.train  # type: ignore[import-not-found] # noqa: F401, PLC0415
    except ImportError as error:
        return str(error)
    return None


def _check() -> int:
    """Say what is here and what is missing, and change nothing."""
    missing = _trainer_available()
    print(f"models folder: {model_dir()}")
    print(f"target:        {model_dir() / SCOUT_MODEL}")
    print(f"already built: {(model_dir() / SCOUT_MODEL).is_file()}")
    if missing is None:
        print("trainer:       ready")
        return 0
    print(f"trainer:       missing ({missing})")
    print(
        "\nInstall the training stack, which Scout deliberately does not depend on:\n"
        "  uv pip install --python core/.venv 'openwakeword[training]' torch\n"
        "Then run this script again. On a laptop expect tens of minutes."
    )
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="report what is installed and stop")
    parser.add_argument("--samples", type=int, default=DEFAULT_SAMPLES, help="clips to synthesise")
    parser.add_argument("--seed", type=int, default=7, help="dataset seed, for a repeatable model")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=REPOSITORY / "build" / "wake_word",
        help="where the synthesised clips are written",
    )
    parser.add_argument(
        "--keep-dataset",
        action="store_true",
        help="leave the clips on disk afterwards, to listen to them",
    )
    args = parser.parse_args(argv)

    if args.check:
        return _check()

    missing = _trainer_available()
    if missing is not None:
        print(f"The trainer is not installed: {missing}", file=sys.stderr)
        return _check()

    clips = plan(args.samples, seed=args.seed)
    print(f"Synthesising {len(clips)} clips into {args.dataset} ...")
    counts = synthesise(clips, _Piper(), args.dataset)
    print(f"  {counts['positive']} positive, {counts['negative']} negative")

    from openwakeword.train import train_model  # noqa: PLC0415 - optional dependency

    target = model_dir() / SCOUT_MODEL
    target.parent.mkdir(parents=True, exist_ok=True)
    print(f"Training. This takes tens of minutes. Writing {target} ...")
    train_model(
        positive_dir=str(args.dataset / "positive"),
        negative_dir=str(args.dataset / "negative"),
        output_path=str(target),
    )
    print(f"Done: {target}")
    if not args.keep_dataset:
        print(f"The clips are still in {args.dataset}; delete them when you are done with them.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
