"""What a started core sets aside, and what it leaves in the environment (T3.35)."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from scout.native import set_for

NAME = "SCOUT_TEST_VARIABLE"

A_CORE_WITH_NOTHING_LOADED_MB = 250
"""Set aside after the imports. It is about 100; with a thread of linear algebra
for each of 16 processors it was over 500."""


def test_a_variable_is_there_for_the_start_and_gone_after(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(NAME, raising=False)

    with set_for(NAME, "1"):
        assert os.environ[NAME] == "1"

    assert NAME not in os.environ


def test_what_the_user_set_is_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(NAME, "8")

    with set_for(NAME, "1"):
        assert os.environ[NAME] == "8"

    assert os.environ[NAME] == "8"


@pytest.mark.skipif(sys.platform != "win32", reason="asks Windows")
def test_starting_the_core_sets_nothing_aside_for_linear_algebra() -> None:
    """In a process of its own: the library reads the variable once, and this
    one has long since loaded it."""
    asked = (
        "import os, sys, scout.__main__\n"
        "status = {k: v for k, v in os.environ.items() if k == 'OPENBLAS_NUM_THREADS'}\n"
        "print('numpy' in sys.modules, status)\n"
        "import psutil\n"
        "print(psutil.Process().memory_info().private // 2**20)\n"
    )
    clean = {k: v for k, v in os.environ.items() if k != "OPENBLAS_NUM_THREADS"}

    said = subprocess.run(  # noqa: S603 - this interpreter, and the lines above
        [sys.executable, "-c", asked],
        env=clean,
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )

    loaded, megabytes = said.stdout.splitlines()
    assert loaded == "True {}", "loaded, with nothing left behind for the programs Scout opens"
    assert int(megabytes) < A_CORE_WITH_NOTHING_LOADED_MB
