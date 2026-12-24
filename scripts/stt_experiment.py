"""Compare transcription settings. Measures only; changes nothing (T1.34).

`F2-speech-to-text.md` §10 records that the current settings cost about 3.1 s
for any command, four times the budget's ceiling, and §12 leaves open what to
do about it. This script is the measurement that question needs: the same clip,
the same engine, one setting changed at a time.

It writes no settings, edits no file and pins no model. Whichever variant wins,
adopting it is a separate task with its own tests -- a benchmark that quietly
changed the engine would make the next measurement meaningless.

    python scripts/stt_experiment.py                 # every variant, 5 runs each
    python scripts/stt_experiment.py --repeat 10
    python scripts/stt_experiment.py --json

What it reports per variant: the median wall clock, and the word errors against
what the clip is known to say. Speed without accuracy is not an improvement --
`tiny` is fast because it hears less.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import subprocess
import sys
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPOSITORY_ROOT / "core" / "src"))

from scout.config import app_paths  # noqa: E402
from scout.log import configure_logging  # noqa: E402
from scout.stt import DEFAULT_SIZE, MODEL_FILES, model_path  # noqa: E402
from scout.timing import BUDGETS, Stage  # noqa: E402

#: What each clip is known to say, for the word errors.
#:
#: `hey_mycroft_test.wav` is the pinned openWakeWord clip -- the only speech in
#: the repository's own model folder. The clips F2 asks for are the team's own
#: voices and are not here (T1.8), so one clip is what there is to measure on,
#: and a word error rate from one clip is an indication rather than a result.
CLIPS: dict[str, str] = {
    "hey_mycroft_test.wav": "hey mycroft",
}

BEAM_SIZE = 5


@dataclass(slots=True)
class Variant:
    """One setting to try, as a difference from what Scout does today."""

    name: str
    why: str
    size: str = DEFAULT_SIZE
    cpu_threads: int = 0
    options: dict[str, Any] = field(default_factory=dict)


def physical_cores() -> int:
    """Physical cores, not threads.

    faster-whisper's own guidance is that hyperthreads do not help a CTranslate2
    decode, and the default (`0`) lets the library choose -- which on Windows
    means every logical processor. Asking Windows is the only reliable way to
    get the physical count without another dependency.
    """
    # The full path, because PATH is not ours to trust for a subprocess.
    powershell = Path(os.environ.get("SYSTEMROOT", "C:/Windows")) / (
        "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    try:
        output = subprocess.run(  # noqa: S603 - a fixed command with no user input
            [
                str(powershell),
                "-NoProfile",
                "-Command",
                "(Get-CimInstance Win32_Processor"
                " | Measure-Object -Property NumberOfCores -Sum).Sum",
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        return int(output.stdout.strip())
    except (ValueError, OSError, subprocess.SubprocessError):
        logical = os.cpu_count() or 2
        return max(1, logical // 2)


def variants() -> list[Variant]:
    """Today's settings, then one change at a time."""
    cores = physical_cores()
    return [
        Variant(
            name="current",
            why="what Scout ships: base, int8, beam 5, language detected, timestamps on",
        ),
        Variant(
            name="temperature 0",
            why="no temperature fallback: one decode instead of up to six",
            options={"temperature": 0.0, "best_of": 1},
        ),
        Variant(
            name="without timestamps",
            why="no per-token timestamps, which Scout never reads",
            options={"without_timestamps": True},
        ),
        Variant(
            name=f"cpu_threads {cores}",
            why="physical cores rather than every logical processor",
            cpu_threads=cores,
        ),
        Variant(
            name="language fixed",
            why="en given rather than detected: detection decodes the first window twice",
            options={"language": "en"},
        ),
        Variant(name="tiny model", why="the smallest model there is", size="tiny"),
    ]


def read_clip(path: Path) -> np.ndarray:
    """A clip as the float samples the engine wants."""
    with wave.open(str(path), "rb") as handle:
        audio = handle.readframes(handle.getnframes())
    return np.frombuffer(audio, dtype=np.int16).astype(np.float32) / 32768.0


def word_errors(said: str, heard: str) -> int:
    """Levenshtein distance in words: substitutions, insertions, deletions.

    The usual word error rate, without the division -- one clip of two words
    makes a percentage look more precise than it is.
    """
    want = said.lower().split()
    got = "".join(c for c in heard.lower() if c.isalnum() or c.isspace()).split()
    previous = list(range(len(got) + 1))
    for i, expected in enumerate(want, start=1):
        current = [i]
        for j, actual in enumerate(got, start=1):
            current.append(
                previous[j - 1]
                if expected == actual
                else 1 + min(previous[j - 1], previous[j], current[j - 1])
            )
        previous = current
    return previous[-1]


async def measure(variant: Variant, repeat: int) -> dict[str, Any]:
    """Run one variant over every clip. Returns what the table prints."""
    from faster_whisper import WhisperModel  # noqa: PLC0415 - costs a second to import

    directory = model_path(variant.size)
    missing = [name for name in MODEL_FILES if not (directory / name).is_file()]
    if missing:
        return {"name": variant.name, "why": variant.why, "skipped": f"{variant.size} not pinned"}

    model = WhisperModel(
        str(directory),
        device="cpu",
        compute_type="int8",
        local_files_only=True,
        cpu_threads=variant.cpu_threads,
    )

    options: dict[str, Any] = {"beam_size": BEAM_SIZE, "vad_filter": False, **variant.options}
    times: list[float] = []
    errors = 0
    heard = ""

    for name, said in CLIPS.items():
        samples = read_clip(app_paths().models_dir / name)
        for run in range(repeat + 1):
            started = time.perf_counter()
            segments, _ = model.transcribe(samples, **options)
            heard = " ".join(segment.text.strip() for segment in segments).strip()
            # The first run loads weights from disk; the core keeps the engine
            # for the life of the process, so that cost is paid once a day.
            if run > 0:
                times.append((time.perf_counter() - started) * 1000)
        errors += word_errors(said, heard)

    return {
        "name": variant.name,
        "why": variant.why,
        "median_ms": round(statistics.median(times), 1),
        "min_ms": round(min(times), 1),
        "max_ms": round(max(times), 1),
        "word_errors": errors,
        "heard": heard,
    }


def table(results: list[dict[str, Any]]) -> None:
    ceiling = BUDGETS[Stage.TRANSCRIBE].ceiling_ms
    print(f"\nclips: {len(CLIPS)}   ceiling: {ceiling} ms   (F2 section 10 measured 3.1 s)\n")
    print(f"{'variant':<22}{'median':>10}{'min':>10}{'max':>10}{'errors':>9}  heard")
    for result in results:
        if "skipped" in result:
            print(f"{result['name']:<22}{'-':>10}{'-':>10}{'-':>10}{'-':>9}  {result['skipped']}")
            continue
        print(
            f"{result['name']:<22}{result['median_ms']:>9.0f}ms{result['min_ms']:>9.0f}ms"
            f"{result['max_ms']:>9.0f}ms{result['word_errors']:>9}  {result['heard']!r}"
        )
    print("\nMeasured only. Nothing here changed a setting.")


async def main_async(repeat: int, as_json: bool) -> int:
    configure_logging(force=True)
    results = [await measure(variant, repeat) for variant in variants()]
    if as_json:
        print(json.dumps({"repeat": repeat, "results": results}, indent=2))
    else:
        table(results)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare transcription settings.")
    parser.add_argument("--repeat", type=int, default=5, help="Timed runs per clip (default 5).")
    parser.add_argument("--json", action="store_true", help="Machine-readable output.")
    arguments = parser.parse_args()
    return asyncio.run(main_async(max(1, arguments.repeat), arguments.json))


if __name__ == "__main__":
    raise SystemExit(main())
