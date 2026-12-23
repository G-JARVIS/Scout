"""Measure transcription against the budget, and fail if it misses.

`03-command-pipeline.md` §7 allows 500 to 900 ms to transcribe a 5 s command,
and `F2-speech-to-text.md` AC1 makes it an acceptance criterion. A number that
nobody measures is a wish, so this reads every WAV in `tests/fixtures/audio`,
transcribes each one, and exits non-zero if the **median** misses the ceiling.

The median rather than the mean: one slow first run while Windows pages the
weights in says nothing about the thirtieth command of the day.

    python scripts/bench_stt.py                  # the fixtures, against the budget
    python scripts/bench_stt.py --repeat 5       # five runs of each clip
    python scripts/bench_stt.py --size small     # a different model, if pinned
    python scripts/bench_stt.py --json           # for CI to keep

Clips are the team's own recordings (T1.8) and are not in the repository: the
fixtures folder holds a README saying what belongs there. With no clips, this
reports that and exits 0 rather than pretending to have measured something.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
import wave
from dataclasses import asdict, dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "core" / "src"))

from scout.audio.format import BYTES_PER_SAMPLE, FORMAT  # noqa: E402
from scout.stt import DEFAULT_SIZE, FasterWhisper, TranscriptionError  # noqa: E402
from scout.timing import BUDGETS, Stage  # noqa: E402

FIXTURES = REPO / "tests" / "fixtures" / "audio"


@dataclass(frozen=True)
class Measurement:
    clip: str
    seconds: float
    stt_ms: float
    ratio: float
    """Milliseconds of work per second of audio. Useful for comparing clips,
    but it does not carry over to a clip of a different length: the cost is a
    fixed 30 s window, not the audio."""

    language: str
    confidence: float
    characters: int


def read_wav(path: Path) -> bytes:
    with wave.open(str(path), "rb") as clip:
        if clip.getframerate() != FORMAT.sample_rate or clip.getnchannels() != FORMAT.channels:
            raise SystemExit(
                f"{path.name} is {clip.getframerate()} Hz with {clip.getnchannels()} channel(s); "
                f"Scout captures {FORMAT.sample_rate} Hz mono"
            )
        return clip.readframes(clip.getnframes())


async def measure(
    engine: FasterWhisper, path: Path, audio: bytes, repeat: int
) -> list[Measurement]:
    seconds = len(audio) / (FORMAT.sample_rate * BYTES_PER_SAMPLE * FORMAT.channels)
    runs: list[Measurement] = []

    for _ in range(repeat):
        started = time.perf_counter()
        transcript = await engine.transcribe(audio)
        elapsed = (time.perf_counter() - started) * 1000
        runs.append(
            Measurement(
                clip=path.name,
                seconds=round(seconds, 2),
                stt_ms=round(elapsed, 1),
                ratio=round(elapsed / seconds, 1) if seconds else 0.0,
                language=transcript.language,
                confidence=round(transcript.confidence, 3),
                characters=len(transcript.text),
            )
        )
    return runs


async def run(size: str, repeat: int, clips: list[Path]) -> tuple[list[Measurement], bool]:
    try:
        engine = FasterWhisper(size=size)
    except TranscriptionError as error:
        raise SystemExit(str(error)) from error

    runs: list[Measurement] = []
    for clip in clips:
        runs.extend(await measure(engine, clip, read_wav(clip), repeat))

    budget = BUDGETS[Stage.TRANSCRIBE]
    # Measured time, not time scaled to five seconds. Whisper pads every call
    # to a 30 s window, so a one-second clip costs about what a five-second one
    # costs (F2 §10) and scaling by duration would turn a short fixture into a
    # fictional disaster. The clip lengths are in the table above: a fixture
    # much shorter than five seconds flatters the result only slightly, and
    # `five-seconds.wav` is there so it does not have to.
    median = statistics.median(run.stt_ms for run in runs)

    width = max(len(run.clip) for run in runs)
    print(f"{'clip':<{width}}  {'audio':>7}  {'stt':>8}  {'ms/s':>7}  lang      conf  chars")
    for run_ in runs:
        print(
            f"{run_.clip:<{width}}  {run_.seconds:>6.2f}s  {run_.stt_ms:>7.0f}ms"
            f"  {run_.ratio:>7.0f}  {run_.language:<8}  {run_.confidence:>4.2f}"
            f"  {run_.characters:>5}"
        )

    print(
        f"\nmedian transcription: {median:.0f} ms"
        f" (budget {budget.floor_ms:.0f}-{budget.ceiling_ms:.0f} ms for a 5 s command,"
        f" {len(runs)} run{'s' if len(runs) != 1 else ''})"
    )
    if median > budget.ceiling_ms:
        print(f"OVER BUDGET by {median - budget.ceiling_ms:.0f} ms")
        return runs, False
    if median < budget.floor_ms:
        print("under the floor: fast, which is worth a look in case a clip is not being decoded")
    return runs, True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size", default=DEFAULT_SIZE, help="Whisper size to measure")
    parser.add_argument("--repeat", type=int, default=3, help="runs per clip")
    parser.add_argument("--json", action="store_true", help="print the measurements as JSON")
    parser.add_argument("--clips", type=Path, default=FIXTURES, help="folder of 16 kHz mono WAVs")
    args = parser.parse_args()

    clips = sorted(Path(args.clips).glob("*.wav"))
    if not clips:
        print(f"no clips in {args.clips}; see its README for what belongs there")
        return 0

    runs, within_budget = asyncio.run(run(args.size, max(1, args.repeat), clips))
    if args.json:
        print(json.dumps([asdict(run) for run in runs], indent=2))
    return 0 if within_budget else 1


if __name__ == "__main__":
    raise SystemExit(main())
