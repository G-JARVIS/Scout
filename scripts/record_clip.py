"""Record a test clip, in the format Scout captures (T1.8).

The evaluation suites and `bench_stt.py` need recordings of real commands, in
real voices, with real accents and real background noise. Nothing else tells
you whether transcription works: T1.3 shipped a wake word that passed every
test and heard nothing, because every test agreed with the implementation.

    python scripts/record_clip.py open-chrome.wav
    python scripts/record_clip.py chrome-kholo.wav --seconds 6
    python scripts/record_clip.py --list

Recording goes through the same capture path Scout uses — same device, same
16 kHz mono frames, same voice detector deciding when you stopped talking — so
a clip that transcribes here is a clip that stands for what Scout will hear.

**These are recordings of someone's voice.** They stay out of the repository:
`.gitignore` excludes `*.wav`, and `tests/fixtures/audio/README.md` says what
belongs in the folder and why it is empty in a fresh clone.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import wave
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "core" / "src"))

from scout.audio import (  # noqa: E402
    FORMAT,
    Capture,
    CaptureLimits,
    MicrophoneSource,
    StopReason,
)
from scout.audio.format import BYTES_PER_SAMPLE  # noqa: E402
from scout.audio.vad import SileroVad, VadError  # noqa: E402

FIXTURES = REPO / "tests" / "fixtures" / "audio"

#: What `F2-speech-to-text.md` §9 and §11 ask for, as something to read out.
WANTED: tuple[tuple[str, str], ...] = (
    ("open-chrome.wav", "open chrome"),
    ("set-volume-thirty.wav", "set volume to thirty"),
    ("whats-the-time.wav", "what's the time"),
    ("search-python-decorators.wav", "search for python decorators"),
    ("play-music-youtube.wav", "play music on youtube"),
    ("chrome-kholo.wav", "chrome kholo"),
    ("volume-thirty-kar-do.wav", "volume thirty kar do"),
    ("gaana-chala-do.wav", "gaana chala do youtube pe"),
    ("python-decorators-samjhao.wav", "mujhe python decorators samjhao"),
    ("kal-ka-kaam.wav", "kal ka kaam kya tha"),
    ("five-seconds.wav", "any command that takes about five seconds to say"),
)


def show_wanted() -> None:
    print("Clips the suites are waiting for, and what to say:\n")
    width = max(len(name) for name, _ in WANTED)
    for name, phrase in WANTED:
        here = "have it" if (FIXTURES / name).is_file() else "missing"
        print(f"  {name:<{width}}  {here:<8}  {phrase}")
    print(f"\nThey go in {FIXTURES}, and stay out of the repository.")


def write_wav(path: Path, audio: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as clip:
        clip.setnchannels(FORMAT.channels)
        clip.setsampwidth(BYTES_PER_SAMPLE)
        clip.setframerate(FORMAT.sample_rate)
        clip.writeframes(audio)


async def record(path: Path, seconds: int) -> int:
    try:
        detector = SileroVad()
    except VadError as error:
        print(f"{error}\nRun python scripts/fetch_models.py first.")
        return 1

    capture = Capture(
        source=MicrophoneSource(),
        detector=detector,
        limits=CaptureLimits(silence_ms=800, no_speech_ms=5000, max_seconds=seconds),
    )

    print(f"Speak now — recording to {path.name}, stopping after 0.8 s of silence.")
    result = await capture.run()

    if result.reason is StopReason.NO_SPEECH:
        print("Nothing was said, so nothing was written.")
        return 1

    # Written before the discard, which is the one place in Scout where audio
    # is meant to reach a disk: the person running this asked for a file.
    write_wav(path, bytes(result.audio))
    result.discard()

    print(
        f"{path}: {result.duration_ms / 1000:.2f} s"
        f" ({result.speech_ms / 1000:.2f} s of speech, stopped on {result.reason})"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", nargs="?", help="file name, for example open-chrome.wav")
    parser.add_argument("--seconds", type=int, default=30, help="hard limit on the recording")
    parser.add_argument("--list", action="store_true", help="what the suites are waiting for")
    args = parser.parse_args()

    if args.list or not args.name:
        show_wanted()
        return 0

    name = args.name if args.name.endswith(".wav") else f"{args.name}.wav"
    path = Path(name) if Path(name).is_absolute() else FIXTURES / name
    if path.exists():
        print(f"{path} exists already; delete it first if you want to record over it.")
        return 1

    return asyncio.run(record(path, max(1, args.seconds)))


if __name__ == "__main__":
    raise SystemExit(main())
