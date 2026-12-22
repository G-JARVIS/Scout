"""Tests for the power reading behind the wake-word gate (T1.3).

The real call is made once, against this machine, because a mocked
`GetSystemPowerStatus` proves only that the mock works. The rest covers the two
answers that are easy to get wrong: a status Windows will not give, and a
machine with no battery.
"""

from __future__ import annotations

import sys
from typing import Any

import pytest

from scout import power
from scout.power import AC_OFFLINE, AC_ONLINE, AC_UNKNOWN, PowerStatus, power_status

MAX_PERCENT = 100


class FakeStatus:
    """Stands in for the structure Windows fills."""

    def __init__(self, line: int, percent: int) -> None:
        self.ACLineStatus = line
        self.BatteryFlag = 0
        self.BatteryLifePercent = percent
        self.SystemStatusFlag = 0
        self.BatteryLifeTime = 0
        self.BatteryFullLifeTime = 0


class FakeCtypes:
    """Enough of ctypes for the module: a call that fills a structure."""

    def __init__(self, line: int, percent: int, *, succeeds: bool = True) -> None:
        self._line = line
        self._percent = percent
        self._succeeds = succeeds
        outer = self

        class Kernel32:
            @staticmethod
            def GetSystemPowerStatus(pointer: Any) -> int:  # noqa: N802 - the Windows name
                pointer.contents.ACLineStatus = outer._line
                pointer.contents.BatteryLifePercent = outer._percent
                return 1 if outer._succeeds else 0

        class Windll:
            kernel32 = Kernel32()

        self.windll = Windll()

    @staticmethod
    def byref(structure: Any) -> Any:
        class Pointer:
            contents = structure

        return Pointer()

    @staticmethod
    def get_last_error() -> int:
        return 6


@pytest.fixture
def fake_ctypes(monkeypatch: pytest.MonkeyPatch) -> Any:
    def install(line: int, percent: int, *, succeeds: bool = True) -> None:
        monkeypatch.setattr(power, "ctypes", FakeCtypes(line, percent, succeeds=succeeds))
        monkeypatch.setattr(power, "_SystemPowerStatus", lambda: FakeStatus(line, percent))
        monkeypatch.setattr(sys, "platform", "win32")

    return install


@pytest.mark.skipif(sys.platform != "win32", reason="GetSystemPowerStatus is a Windows call")
def test_this_machine_answers() -> None:
    """One unmocked call, so the structure and the call convention are real."""
    status = power_status()

    assert isinstance(status.on_mains, bool)
    assert status.on_mains != status.on_battery
    if status.battery_percent is not None:
        assert 0 <= status.battery_percent <= MAX_PERCENT


def test_plugged_in_is_read_as_mains(fake_ctypes: Any) -> None:
    fake_ctypes(AC_ONLINE, 86)
    status = power_status()

    assert status.on_mains
    assert status.battery_percent == 86
    assert status.known


def test_unplugged_is_read_as_battery(fake_ctypes: Any) -> None:
    fake_ctypes(AC_OFFLINE, 42)
    status = power_status()

    assert status.on_battery
    assert not status.on_mains
    assert status.battery_percent == 42


def test_a_machine_with_no_battery_reports_none(fake_ctypes: Any) -> None:
    """A desktop: plugged in, and the percentage means nothing."""
    fake_ctypes(AC_ONLINE, 255)
    status = power_status()

    assert status.on_mains
    assert status.battery_percent is None


def test_an_unknown_line_status_is_marked_unknown(fake_ctypes: Any) -> None:
    """Windows says it does not know; the gate should not pretend otherwise."""
    fake_ctypes(AC_UNKNOWN, 50)
    status = power_status()

    assert not status.known
    assert status.on_mains, "unknown must not silently disable the wake word"


def test_a_failed_call_does_not_raise(fake_ctypes: Any) -> None:
    """The wake-word gate asks on every pass; it cannot be a source of crashes."""
    fake_ctypes(AC_OFFLINE, 10, succeeds=False)
    status = power_status()

    assert status.on_mains
    assert not status.known
    assert status.battery_percent is None


def test_the_status_is_frozen() -> None:
    status = PowerStatus(on_mains=True, battery_percent=50, known=True)

    with pytest.raises(AttributeError):
        status.on_mains = False  # type: ignore[misc]
