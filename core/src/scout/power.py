"""Whether the laptop is on mains power (T1.3).

The design spec's risk table asks for one thing from this module: "wake word only
when plugged in, unless the user turns it on". An always-listening detector costs
battery, and a laptop at 14% is not the place to spend it by default.

Read through `GetSystemPowerStatus`, which Windows answers from the power
subsystem. No dependency, no polling thread: the wake-word gate asks when it
needs to know, which is on arming and on each battery notification.

This is not the `system.power` plugin capability (`05-ipc-protocol.md`). That one
is a user-facing tool a plugin may be granted; this is a fact the core reads
about its own machine.
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from dataclasses import dataclass
from typing import Final

from scout.log import get_logger

__all__ = ["PowerStatus", "on_mains_power", "power_status"]

log = get_logger(__name__)

# From winbase.h: SYSTEM_POWER_STATUS.ACLineStatus.
AC_OFFLINE: Final = 0
AC_ONLINE: Final = 1
AC_UNKNOWN: Final = 255

BATTERY_PERCENT_UNKNOWN: Final = 255


class _SystemPowerStatus(ctypes.Structure):
    _fields_ = (
        ("ACLineStatus", wintypes.BYTE),
        ("BatteryFlag", wintypes.BYTE),
        ("BatteryLifePercent", wintypes.BYTE),
        ("SystemStatusFlag", wintypes.BYTE),
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    )


@dataclass(frozen=True, slots=True)
class PowerStatus:
    """What Windows says about power right now."""

    on_mains: bool
    """True when plugged in. A desktop with no battery reads as plugged in."""

    battery_percent: int | None
    """0 to 100, or None when there is no battery or Windows does not know."""

    known: bool
    """False when the answer is a guess: an unreadable status, or another OS."""

    @property
    def on_battery(self) -> bool:
        return not self.on_mains


def power_status() -> PowerStatus:
    """Read the current power status.

    Never raises. An unreadable status is reported as plugged in but `known`
    False, because the alternative — treating "do not know" as "on battery" —
    would silently disable the wake word on a machine that is in fact plugged in,
    and the user would have no way to tell why.
    """
    if sys.platform != "win32":  # pragma: no cover - the shell is Windows only
        return PowerStatus(on_mains=True, battery_percent=None, known=False)

    status = _SystemPowerStatus()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
        log.warning("power.unreadable", error=ctypes.get_last_error())
        return PowerStatus(on_mains=True, battery_percent=None, known=False)

    line = status.ACLineStatus & 0xFF
    percent = status.BatteryLifePercent & 0xFF

    return PowerStatus(
        on_mains=line != AC_OFFLINE,
        battery_percent=None if percent == BATTERY_PERCENT_UNKNOWN else percent,
        known=line != AC_UNKNOWN,
    )


def on_mains_power() -> bool:
    """Shorthand for the wake-word gate."""
    return power_status().on_mains
