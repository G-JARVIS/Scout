"""The guard that keeps the suite off the computer it runs on.

Every test here asks whether a name is blocked **before** calling it. If the
guard were broken, these would fail on that question rather than lock the
machine or open a browser while finding out.
"""

from __future__ import annotations

import asyncio
import ctypes
import importlib
import os
import subprocess
import sys
import webbrowser
from typing import Any

import mss
import pytest

from scout.capabilities.system import WindowsAudio, WindowsDisplay
from tests.machine import (
    FILE_OPERATION,
    NATIVE,
    Blocked,
    MachineGuard,
    TouchedTheMachineError,
    _ReadOnlyEndpoint,
)

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows calls")

NOTHING = "no-such-program-for-the-machine-guard"


def refused(guard: MachineGuard, call: Any, *args: Any) -> None:
    assert isinstance(call, Blocked), f"{call!r} is the real one"
    with pytest.raises(TouchedTheMachineError):
        call(*args)
    assert len(guard.taken()) == 1, "the attempt is written down as well as refused"


def test_a_program_cannot_be_opened(machine_guard: MachineGuard) -> None:
    refused(machine_guard, os.startfile, NOTHING)
    refused(machine_guard, os.system, NOTHING)


def test_a_browser_cannot_be_opened(machine_guard: MachineGuard) -> None:
    refused(machine_guard, webbrowser.open, "https://example.test")


def test_the_screen_cannot_be_captured(machine_guard: MachineGuard) -> None:
    refused(machine_guard, mss.mss)


@pytest.mark.parametrize("command", [[NOTHING], NOTHING, ["C:/Windows/" + NOTHING + ".exe", "/s"]])
def test_a_process_cannot_be_started(machine_guard: MachineGuard, command: Any) -> None:
    with pytest.raises(TouchedTheMachineError):
        subprocess.run(command, check=False)  # noqa: S603 - a program that does not exist
    assert machine_guard.taken()


async def test_nor_through_asyncio(machine_guard: MachineGuard) -> None:
    with pytest.raises(TouchedTheMachineError):
        await asyncio.create_subprocess_exec(NOTHING)
    assert machine_guard.taken()


def test_this_interpreter_can_still_run_a_script() -> None:
    done = subprocess.run([sys.executable, "-c", "print(1)"], check=True, capture_output=True)
    assert done.stdout.strip() == b"1"


@pytest.mark.parametrize("name", sorted(NATIVE))
def test_a_native_call_is_blocked_however_the_library_was_opened(
    machine_guard: MachineGuard, name: str
) -> None:
    refused(machine_guard, getattr(ctypes.windll.user32, name))
    refused(machine_guard, getattr(ctypes.WinDLL("user32", use_last_error=True), name))


def test_a_file_cannot_be_recycled(machine_guard: MachineGuard) -> None:
    comtypes: Any = importlib.import_module("comtypes")

    assert "MachineGuard" in comtypes.CoCreateInstance.__qualname__
    with pytest.raises(TouchedTheMachineError):
        comtypes.CoCreateInstance(comtypes.GUID(FILE_OPERATION))
    assert machine_guard.taken()


def test_the_volume_can_be_read_and_not_set(machine_guard: MachineGuard) -> None:
    class Endpoint:
        def GetMasterVolumeLevelScalar(self) -> float:  # noqa: N802 - the interface's own name
            return 0.5

        def SetMasterVolumeLevelScalar(self, level: float, context: None) -> None:  # noqa: N802 - as above
            raise AssertionError("reached the device")

    endpoint = _ReadOnlyEndpoint(machine_guard, Endpoint())

    assert endpoint.GetMasterVolumeLevelScalar() == 0.5
    refused(machine_guard, endpoint.SetMasterVolumeLevelScalar, 0.3, None)


def test_the_real_volume_and_brightness_go_through_the_guard(machine_guard: MachineGuard) -> None:
    assert "MachineGuard" in WindowsAudio._endpoint.__qualname__
    refused(machine_guard, WindowsDisplay._wmi)


pytest_plugins = ["pytester"]


def run_a_suite(pytester: pytest.Pytester, body: str) -> pytest.RunResult:
    """A small suite of its own, under the same guard."""
    pytester.makeconftest("from tests.conftest import machine_guard")
    pytester.makeini(
        "[pytest]\n"
        "asyncio_default_fixture_loop_scope = function\n"
        "markers =\n    real_machine: acts on the machine"
    )
    pytester.makepyfile(body)
    return pytester.runpytest_inprocess("-p", "no:cacheprovider")


def test_a_swallowed_refusal_still_fails_the_test(pytester: pytest.Pytester) -> None:
    """What the plugin host does with an exception, and why raising is not enough."""
    result = run_a_suite(
        pytester,
        f"""
        import contextlib, os

        def test_swallows():
            with contextlib.suppress(Exception):
                os.startfile({NOTHING!r})
        """,
    )

    result.assert_outcomes(passed=1, errors=1)
    result.stdout.fnmatch_lines(["*tried to act on the computer: os.startfile*"])


def test_a_marked_test_is_let_through(pytester: pytest.Pytester) -> None:
    """To the real call, which says there is no such file."""
    result = run_a_suite(
        pytester,
        f"""
        import os
        import pytest

        @pytest.mark.real_machine
        def test_marked():
            with pytest.raises(FileNotFoundError):
                os.startfile({NOTHING!r})
        """,
    )

    result.assert_outcomes(passed=1)
