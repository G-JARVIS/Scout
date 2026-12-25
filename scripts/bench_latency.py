"""The latency benchmark harness (T0.9, extended for T1.31).

Runs every stage that exists today, records per-stage timings, and writes a
report under ``benchmarks/``. Each stage of `03-command-pipeline.md` §7 is
either measured or listed as pending **with the reason it cannot be measured
here**, so a report never covers less than the budget table without saying so.

Three kinds of stage are deliberately not measured on a developer's desktop:

- **Anything that needs a device.** The trigger stage starts at a key press or
  a wake word; both need a microphone, and a figure from a machine with a
  different audio stack is not the figure the budget is about.
- **Anything that changes the machine.** Tool execution means launching an
  application or changing the volume. A benchmark that opens Chrome fifty
  times is not a benchmark anyone will run.
- **Anything that needs the network.** The model's first token is a figure
  about somebody else's service on somebody else's day; a recorded response
  measures this harness, not the provider.

What is measured: the rule router (which is pure computation), transcription
and speech synthesis when their models are on the machine, and the plumbing
every stage sits on — the event bus, the encrypted store, IPC validation.

Two things the spec leaves open, decided here and marked as decisions:

- **Where results live.** ``benchmarks/<name>.json``, committed, so a release
  can be compared with the one before it without a server.
- **What counts as a regression.** A stage over its budget ceiling fails
  ``--check``. Comparing with the previous run needs a baseline on the
  reference laptop, which does not exist yet — the machine is a human task
  (T0.8/T0.9) and no number measured on a developer's desktop should stand in
  for it.

Usage:
    python scripts/bench_latency.py                  # measure and print
    python scripts/bench_latency.py --write          # also write the report
    python scripts/bench_latency.py --check          # non-zero if over budget
    python scripts/bench_latency.py --iterations 50
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import platform
import statistics
import sys
import tempfile
import wave
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from scout import __version__
from scout.audio import FORMAT
from scout.bus import EventBus, TriggerEvent
from scout.guard import Guard
from scout.ipc import parse_frame
from scout.ipc.protocol import Frame
from scout.log import configure_logging
from scout.pipeline import Pipeline
from scout.plugins import PluginHost, read_manifest
from scout.router import Rule, RuleRouter
from scout.sdk import Capabilities
from scout.store import apply_migrations, open_database
from scout.store.records import start_session
from scout.stt.whisper import FasterWhisper, model_path
from scout.timing import BUDGETS, Stage, Timeline
from scout.tts import PiperTts, default_voice_path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
REPORTS = REPOSITORY_ROOT / "benchmarks"

# A key for a throwaway database. Not a secret: it opens nothing but the file
# this script creates in a temporary directory and deletes on the way out.
BENCH_KEY = "b" * 64

#: The speech clip the transcription stage is measured on.
#:
#: Silence was the first attempt and measured nothing: faster-whisper returns
#: from a silent buffer in a quarter of a millisecond, which is a true figure
#: about silence and a useless one about transcription. The budget is stated
#: against a real command, so the stage needs real speech.
CLIP = "hey_mycroft_test.wav"

_ROUTER: RuleRouter | None = None
_PIPELINE: Pipeline | None = None
_CLIP_FRAMES: bytes | None = None
_TRANSCRIBER: FasterWhisper | None = None
_VOICE: PiperTts | None = None

#: Stages the pipeline will fill in, listed so a report says what is missing
#: rather than quietly covering less than the budget table.
PENDING_STAGES: dict[Stage, str] = {
    Stage.TRIGGER: "needs a microphone and a real key press; not measurable here",
    Stage.LLM_FIRST_TOKEN: "needs the network; a recorded response measures this harness",
    Stage.TOTAL_COMPLEX: "needs the network: a complex command is one the model answers",
    Stage.CONFIRM: "measures how long the user took to answer, so there is nothing to bench",
}

#: Stages measured only when their model is on the machine. CI has none, and a
#: figure silently missing is worse than one reported as absent.
MODEL_STAGES: dict[Stage, str] = {
    Stage.TRANSCRIBE: "no speech model or no clip; run scripts/fetch_models.py",
    Stage.FIRST_AUDIO: "no voice model; run scripts/fetch_models.py",
}


async def _bus_round_trip() -> None:
    """One event from publish to a subscriber's return."""
    delivered = asyncio.Event()

    async def subscriber(_event: object) -> None:
        delivered.set()

    async with EventBus() as bus:
        bus.subscribe(TriggerEvent, subscriber)
        await bus.publish(TriggerEvent(type="trigger", source="hotkey"))
        await delivered.wait()


async def _store_open_and_migrate() -> None:
    """Opening the encrypted database and bringing the schema up to date."""
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "bench.db"
        connection = open_database(path, BENCH_KEY)
        try:
            apply_migrations(connection, path)
        finally:
            connection.close()


async def _ipc_validation() -> None:
    """Validating one frame, which happens on every message in both directions."""
    frame = json.dumps(
        {
            "protocol": "1.0",
            "id": str(uuid4()),
            "ts": "2026-12-21T09:14:03.002Z",
            "type": "command.submit",
            "corr_id": None,
            "payload": {"text": "volume 30", "session_id": None},
        }
    )
    parse_frame(frame)


def _router() -> RuleRouter:
    """The router over every shipped plugin's phrases, built once.

    Built once because the real core builds it once, at start-up: including
    manifest loading in a per-command figure would measure something that
    happens before the first command.
    """
    global _ROUTER  # noqa: PLW0603 - the cache is the point
    if _ROUTER is None:
        rules: list[Rule] = []
        for directory in sorted((REPOSITORY_ROOT / "plugins").iterdir()):
            if (directory / "plugin.toml").is_file():
                # `Manifest.rules` rather than the raw table: the host builds
                # them that way, and two ways of turning a manifest into rules
                # is one way too many.
                rules.extend(read_manifest(directory).rules)
        _ROUTER = RuleRouter(rules)
    return _ROUTER


class _Apps:
    """Stands in for Windows, so the benchmark launches nothing."""

    async def launch(self, name: str) -> str:
        return name


class _Audio:
    def __init__(self) -> None:
        self._level = 40

    async def volume(self) -> int:
        return self._level

    async def set_volume(self, percent: int) -> None:
        self._level = percent


async def _nowhere(frame: Frame) -> None:
    """Where the benchmark's frames go. The shell is not part of the figure."""
    del frame  # the shell is not part of the figure


def _pipeline() -> Pipeline:
    """The real pipeline, over the real plugins, with the OS and model doubled.

    Built once: the core builds it once, and loading four manifests is start-up
    work rather than per-command work.
    """
    global _PIPELINE  # noqa: PLW0603 - the cache is the point
    if _PIPELINE is None:
        folder = Path(tempfile.mkdtemp(prefix="scout-bench-")) / "scout.db"
        connection = open_database(folder, BENCH_KEY)
        apply_migrations(connection, folder)

        guard = Guard()
        host = PluginHost(guard, Capabilities(apps=_Apps(), audio=_Audio()))
        host.load_all(REPOSITORY_ROOT / "plugins")
        _PIPELINE = Pipeline(
            send=_nowhere,
            host=host,
            router=RuleRouter(host.rules),
            guard=guard,
            connection=connection,
            session_id=start_session(connection, channel="text"),
        )
    return _PIPELINE


async def _tool() -> None:
    """One guarded tool call (`Stage.TOOL`, 300 ms).

    Against a fake operating system, so what this measures is Scout's own
    overhead -- the Guard's check, the schema validation, building the plugin's
    context -- and not how long Windows takes to open an application. A
    benchmark that launched Chrome fifty times would measure Chrome, and would
    leave fifty windows open.
    """
    host = _pipeline()._host
    await host.call("system", "set_volume", {"percent": 30})


async def _total_simple() -> None:
    """A whole simple command (`Stage.TOTAL_SIMPLE`, 1200 ms).

    The typed path: route, Guard, plugin, reply, and the rows in the encrypted
    database. What it leaves out is the microphone and the transcriber, which
    are measured as their own stages -- `transcribe` is 3.1 s on this machine,
    so a spoken simple command is that figure plus this one, and the spec's
    1200 ms budget is for the pair. Reporting them together under one name
    would hide which half is the problem.
    """
    await _pipeline().typed("set the volume to 30")


async def _route() -> None:
    """The rule router, over the real manifests (`Stage.ROUTE`, 20 ms).

    A phrase that matches and one that does not cost about the same, because
    every rule is scored either way; this measures the matching one, which is
    the case a user is waiting on.
    """
    _router().route("set the volume to thirty")


def _clip_path() -> Path:
    """Where the pinned speech clip lives, next to the model."""
    return model_path().parent / CLIP


def _clip() -> bytes:
    """The clip's frames, read once."""
    global _CLIP_FRAMES  # noqa: PLW0603 - read once, not once per iteration
    if _CLIP_FRAMES is None:
        with wave.open(str(_clip_path()), "rb") as clip:
            if clip.getframerate() != FORMAT.sample_rate:
                raise RuntimeError(f"{CLIP} is not {FORMAT.sample_rate} Hz")
            _CLIP_FRAMES = clip.readframes(clip.getnframes())
    return _CLIP_FRAMES


async def _transcribe() -> None:
    """Transcribing a recorded command (`Stage.TRANSCRIBE`, 500-900 ms)."""
    global _TRANSCRIBER  # noqa: PLW0603 - loaded once, like the real core does
    if _TRANSCRIBER is None:
        _TRANSCRIBER = FasterWhisper()
    await _TRANSCRIBER.transcribe(_clip())


async def _first_audio() -> None:
    """Synthesising a short reply (`Stage.FIRST_AUDIO`, 300 ms).

    Synthesis only. Playing it would measure the sound card, and the budget is
    about how long the user waits before Scout starts talking.
    """
    global _VOICE  # noqa: PLW0603 - loaded once, like the real core does
    if _VOICE is None:
        _VOICE = PiperTts()
    _VOICE.speak("Chrome is open.")


#: What can be measured today.
#:
#: Entries named after a `Stage` are compared with that stage's budget; the
#: others are plumbing, kept under their own names so nothing here is mistaken
#: for a pipeline measurement.
HARNESS: dict[str, Callable[[], Awaitable[None]]] = {
    "bus_round_trip": _bus_round_trip,
    "store_open_and_migrate": _store_open_and_migrate,
    "ipc_validation": _ipc_validation,
    Stage.ROUTE.value: _route,
    Stage.TOOL.value: _tool,
    Stage.TOTAL_SIMPLE.value: _total_simple,
}


def model_stages() -> tuple[dict[str, Callable[[], Awaitable[None]]], dict[Stage, str]]:
    """Which model stages this machine can run, and why the others cannot.

    Returns rather than mutating `HARNESS`: a function that edits a module
    global cannot be called twice, and cannot be called by a test at all
    without changing what every later test measures. `main` applies the result.
    """
    available: dict[str, Callable[[], Awaitable[None]]] = {}
    missing: dict[Stage, str] = {}

    if model_path().is_dir() and _clip_path().is_file():
        available[Stage.TRANSCRIBE.value] = _transcribe
    else:
        missing[Stage.TRANSCRIBE] = MODEL_STAGES[Stage.TRANSCRIBE]

    if default_voice_path().is_file():
        available[Stage.FIRST_AUDIO.value] = _first_audio
    else:
        missing[Stage.FIRST_AUDIO] = MODEL_STAGES[Stage.FIRST_AUDIO]

    return available, missing


async def run(iterations: int) -> dict[str, list[float]]:
    """Measure every harness stage ``iterations`` times.

    Each stage runs once untimed first. A model is loaded on the first call and
    kept, exactly as the core does, so counting that call would report a
    start-up cost as though the user paid it on every command -- and would also
    hide the real figure behind it.
    """
    samples: dict[str, list[float]] = {name: [] for name in HARNESS}

    for stage in HARNESS.values():
        await stage()

    for _ in range(iterations):
        for name, stage in HARNESS.items():
            timeline = Timeline()
            with timeline.measure(name):
                await stage()
            samples[name].append(timeline.stages[name])

    return samples


def summarise(samples: dict[str, list[float]]) -> dict[str, dict[str, float]]:
    """Median, p95 and worst case per stage.

    The median is what the spec's targets are stated against; p95 is what a
    user actually notices on a bad run.
    """
    summary: dict[str, dict[str, float]] = {}
    for name, values in samples.items():
        ordered = sorted(values)
        index = max(0, round(0.95 * len(ordered)) - 1)
        summary[name] = {
            "runs": len(ordered),
            "median_ms": round(statistics.median(ordered), 3),
            "p95_ms": round(ordered[index], 3),
            "max_ms": round(ordered[-1], 3),
        }
    return summary


def build_report(
    summary: dict[str, dict[str, float]],
    iterations: int,
    pending: dict[Stage, str] | None = None,
) -> dict[str, Any]:
    return {
        "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "core_version": __version__,
        "iterations": iterations,
        "machine": {
            "python": platform.python_version(),
            "processor": platform.processor() or "unknown",
            "release": platform.platform(terse=True),
            # True only when a report is taken on the reference laptop
            # (Core i5, 8 GB, no GPU). Set by hand; nothing can detect it.
            "is_reference_laptop": False,
        },
        "measured": summary,
        "budgets": {
            stage.value: {
                "ceiling_ms": budget.ceiling_ms,
                "floor_ms": budget.floor_ms,
                "note": budget.note,
            }
            for stage, budget in BUDGETS.items()
        },
        "pending": {
            stage.value: reason for stage, reason in {**PENDING_STAGES, **(pending or {})}.items()
        },
    }


def _display(path: Path) -> str:
    """A path relative to the repository when it is inside it, else as given."""
    try:
        return str(path.relative_to(REPOSITORY_ROOT))
    except ValueError:
        return str(path)


def print_table(report: dict[str, Any]) -> None:
    print(f"core {report['core_version']}, {report['iterations']} iterations")
    print(f"{'stage':<26}{'median':>10}{'p95':>10}{'max':>10}")
    for name, figures in report["measured"].items():
        print(
            f"{name:<26}{figures['median_ms']:>9.2f}ms"
            f"{figures['p95_ms']:>9.2f}ms{figures['max_ms']:>9.2f}ms"
        )
    print(f"\nstages not measured here: {len(report['pending'])}")
    for stage, reason in report["pending"].items():
        print(f"  {stage:<22}{reason}")


def over_budget(report: dict[str, Any]) -> dict[str, float]:
    """Harness stages that exceed a budget of the same name."""
    over: dict[str, float] = {}
    for name, figures in report["measured"].items():
        budget = BUDGETS.get(Stage(name)) if name in set(Stage) else None
        if budget is not None:
            excess = budget.exceeded_by(float(figures["median_ms"]))
            if excess > 0:
                over[name] = excess
    return over


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Record per-stage latency.")
    parser.add_argument("--iterations", type=int, default=20, help="Runs per stage (default 20).")
    parser.add_argument("--write", action="store_true", help="Write the report to benchmarks/.")
    parser.add_argument("--check", action="store_true", help="Exit non-zero if a stage is over.")
    parser.add_argument("--name", default="latest", help="Report file name without .json.")
    arguments = parser.parse_args(argv)

    if arguments.iterations < 1:
        parser.error("--iterations must be at least 1")

    # The harness measures; it does not narrate. Anything the stages log would
    # also be work the stages are timed on.
    configure_logging(logging.WARNING, force=True)

    # Decided before anything is measured, so the report lists what was
    # skipped rather than quietly omitting it.
    available, missing = model_stages()
    HARNESS.update(available)

    report = build_report(
        summarise(asyncio.run(run(arguments.iterations))), arguments.iterations, missing
    )
    print_table(report)

    if arguments.write:
        REPORTS.mkdir(parents=True, exist_ok=True)
        destination = REPORTS / f"{arguments.name}.json"
        destination.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"\nwrote {_display(destination)}")

    if arguments.check:
        exceeded = over_budget(report)
        if exceeded:
            for stage, excess in exceeded.items():
                print(f"{stage} is {excess:.2f}ms over its budget", file=sys.stderr)
            return 1
        print("\nevery measured stage is inside its budget")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
