"""The budgets for starting and for waiting (07 §2, T3.38).

Starting a core belongs to the script, which CI runs. Here: what counts as over, that
the numbers are the specification's, and that memory is counted for a real process.
"""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

import pytest

import bench_start
from bench_start import (
    BARE_MEMORY_MB,
    MEMORY_MB,
    START_SECONDS,
    Measured,
    committed_mb,
    main,
    over,
)
from smoke_core import _lend

QUALITY = Path(__file__).resolve().parents[2] / "docs" / "specs" / "07-quality.md"


def measured(*, seconds: float = 1.0, megabytes: float = 100.0) -> Measured:
    return Measured(starts=(seconds,), idle_mb=megabytes)


def test_inside_both_budgets_is_a_pass() -> None:
    assert over(measured(seconds=START_SECONDS, megabytes=MEMORY_MB)) == []


def test_each_budget_is_checked_and_named() -> None:
    found = over(measured(seconds=START_SECONDS + 0.1, megabytes=MEMORY_MB + 1))

    assert len(found) == 2
    assert "start" in found[0]
    assert "memory" in found[1]


def test_one_slow_start_among_several_is_not_a_slow_scout() -> None:
    """The middle one counts: something else may have been using the computer."""
    assert over(Measured(starts=(2.0, 2.1, 30.0), idle_mb=1.0)) == []
    assert over(Measured(starts=(2.0, 29.0, 30.0), idle_mb=1.0)) != []


def test_a_shared_runner_may_be_slower_but_not_bigger() -> None:
    slow_and_big = measured(seconds=START_SECONDS + 5, megabytes=MEMORY_MB + 1)

    assert [line for line in over(slow_and_big, seconds=30) if "start" in line] == []
    assert len(over(slow_and_big, seconds=30)) == 1


def test_a_core_without_models_has_a_smaller_budget() -> None:
    """Otherwise CI, which has none, would let it grow to five times its size."""
    assert over(Measured(starts=(1.0,), idle_mb=BARE_MEMORY_MB + 1, models=False)) != []
    assert over(Measured(starts=(1.0,), idle_mb=BARE_MEMORY_MB + 1, models=True)) == []


def test_lent_models_are_not_deleted_with_the_profile(tmp_path: Path) -> None:
    """The profile is deleted after every start, and the models are the user's own."""
    installed = tmp_path / "installed"
    (installed / "whisper-base").mkdir(parents=True)
    (installed / "whisper-base" / "model.bin").write_bytes(b"weights")

    _lend(installed, tmp_path / "profile" / "models")
    lent = tmp_path / "profile" / "models" / "whisper-base" / "model.bin"
    assert lent.read_bytes() == b"weights"
    shutil.rmtree(tmp_path / "profile")

    assert (installed / "whisper-base" / "model.bin").read_bytes() == b"weights"


def test_the_budgets_are_the_ones_the_specification_gives() -> None:
    spec = QUALITY.read_text(encoding="utf-8")
    seconds = re.search(r"\| Core start, .*?\| under (\d+) s", spec)
    megabytes = re.search(r"\| Core memory, .*?\| under (\d+) MB, or (\d+) MB without", spec)

    assert seconds is not None
    assert megabytes is not None
    assert float(seconds[1]) == START_SECONDS
    assert (float(megabytes[1]), float(megabytes[2])) == (MEMORY_MB, BARE_MEMORY_MB)


def test_memory_is_counted_for_a_real_process() -> None:
    """This one: a test run is somewhere between a few megabytes and a few gigabytes."""
    assert 5 < committed_mb(os.getpid()) < 8000


def test_the_check_fails_when_a_budget_is_missed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        bench_start, "measure", lambda *_args, **_options: measured(megabytes=MEMORY_MB + 1)
    )

    assert main(["--check"]) == 1
    assert "memory" in capsys.readouterr().err
    assert main([]) == 0, "without --check it only says"
