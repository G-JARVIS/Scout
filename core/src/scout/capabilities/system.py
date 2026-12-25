"""Volume, brightness, media keys and power (T1.23).

Each of these is a small piece of Windows that Scout touches, and each is here
rather than in the `system` plugin so that there is one implementation to
review. `02-architecture.md` §2: "Only Plugins touch the PC, and only after the
Guard" — a plugin is still the only caller, and this is the code it calls.

**Clamping, and why it is here rather than in the validator.**
`F7-system-controls.md` §4.5 says an out-of-range volume is "clamped, not
refused: 'volume 500' means 'as loud as it goes', which is what the user
meant". `04-security-privacy.md` §4 says every argument is validated against
its schema, reject never coerce. Both hold, because they are about different
things: the schema says `percent` is a whole number and refuses `"loud"`, a
list or 30.5; the device range is this module's business, and clamping to it
is documented behaviour the user is told about rather than a silent conversion
of something unvalidated. The manifests for volume and brightness therefore
declare **no** minimum or maximum, and `shutdown` declares 0 to 60 because a
three-hour delayed shutdown is not what anybody meant.
"""

from __future__ import annotations

import asyncio
import ctypes
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Final

from scout.log import get_logger

__all__ = [
    "MEDIA_KEYS",
    "CapabilityError",
    "WindowsAudio",
    "WindowsDisplay",
    "WindowsMedia",
    "WindowsPower",
    "clamp",
]

log = get_logger(__name__)

MAX_DELAY_SECONDS: Final = 60
"""`F7-system-controls.md` §5: `delay_seconds` 0-60."""

MEDIA_KEYS: Final[dict[str, int]] = {
    # Virtual key codes. `F7-system-controls.md` §5 names exactly these four.
    "play_pause": 0xB3,
    "next": 0xB0,
    "previous": 0xB1,
    "stop": 0xB2,
}

_KEYEVENTF_KEYUP: Final = 0x0002


class CapabilityError(RuntimeError):
    """Windows could not do it: no audio device, no brightness control.

    A plugin turns this into a result the user hears, because "this laptop's
    screen brightness is not controllable" is information, not a crash.
    """


def clamp(value: int, low: int = 0, high: int = 100) -> int:
    """Hold a value inside the range a device actually has."""
    return max(low, min(high, value))


@contextmanager
def _com() -> Iterator[None]:
    """COM, initialised for the thread this runs on (T2.34).

    COM is per-thread, and `asyncio.to_thread` hands the work to a fresh worker
    from the default executor: the audio API and WMI both fail there with
    "CoInitialize has not been called", however many times another thread has
    initialised it. Importing comtypes initialises the importing thread only,
    which is why this looked like it worked -- the first call ran on whichever
    thread happened to do the import.

    Only a started core shows it. Every unit test passes a fake audio device
    and never reaches COM at all, so a live volume command is the test that
    found this.
    """
    try:
        import comtypes  # noqa: PLC0415 - imported here for the same reason as pycaw
    except ImportError as error:  # pragma: no cover - the dependency is pinned
        raise CapabilityError("the COM library is not installed") from error

    # comtypes builds both of these from the COM runtime when it is imported, so
    # they exist at run time and in nothing a type checker can read.
    comtypes.CoInitialize()  # type: ignore[attr-defined]
    try:
        yield
    finally:
        comtypes.CoUninitialize()  # type: ignore[attr-defined]


class WindowsAudio:
    """The `audio` capability, through the Core Audio API.

    pycaw is imported inside the methods rather than at the top of the module:
    it initialises COM, and a core that cannot start on a machine with no audio
    device would be a worse failure than a volume command that says so.
    """

    @staticmethod
    def _endpoint() -> object:
        """The default output device's volume interface.

        `EndpointVolume` rather than activating the interface here: the library
        returns a device wrapper, not the raw COM device, so the older
        `Activate` call raised `AttributeError` on a real machine. Asking the
        wrapper for the interface it already knows how to build is both shorter
        and the library's own supported way in.
        """
        try:
            # COMError comes from the C module rather than from comtypes, which
            # only re-exports it: the re-export is invisible to a type checker.
            from _ctypes import COMError  # noqa: PLC0415 - COM, see _com

            from pycaw.pycaw import AudioUtilities  # noqa: PLC0415 - COM, see _com
        except ImportError as error:  # pragma: no cover - the dependency is pinned
            raise CapabilityError("the audio library is not installed") from error

        try:
            # A machine with nothing to play through does not answer with None:
            # asking for the default endpoint raises "element not found", and a
            # build runner and a desktop with every output disabled both land
            # here. The user should hear a sentence, not a COM status code.
            speakers = AudioUtilities.GetSpeakers()
            if speakers is None:
                raise CapabilityError("this machine has no audio output device")
            # comtypes builds an interface's methods at run time from the COM type
            # information, so neither the pointer type nor the methods on it can be
            # described to a type checker.
            endpoint: object = speakers.EndpointVolume
        except COMError as error:
            raise CapabilityError("this machine has no audio output device") from error
        return endpoint

    async def volume(self) -> int:
        """The current output volume, 0 to 100."""

        def read() -> int:
            with _com():
                endpoint = self._endpoint()
                level: float = endpoint.GetMasterVolumeLevelScalar()  # type: ignore[attr-defined]
            return round(level * 100)

        return await asyncio.to_thread(read)

    async def set_volume(self, percent: int) -> None:
        """Set the output volume. Values outside 0 to 100 are clamped."""
        wanted = clamp(percent)

        def write() -> None:
            with _com():
                endpoint = self._endpoint()
                endpoint.SetMasterVolumeLevelScalar(wanted / 100, None)  # type: ignore[attr-defined]

        await asyncio.to_thread(write)
        log.info("system.volume_set", percent=wanted)


class WindowsDisplay:
    """The `display` capability, through WMI's brightness methods.

    Only a laptop panel that reports `WmiMonitorBrightnessMethods` can be set
    this way, which is most of them and not all. An external monitor on DDC/CI
    is a different interface and is not v0.1's problem; a machine that cannot
    do it gets told so.
    """

    @staticmethod
    def _wmi() -> object:
        try:
            from comtypes.client import CoGetObject  # noqa: PLC0415 - COM init
        except ImportError as error:  # pragma: no cover - the dependency is pinned
            raise CapabilityError("the COM library is not installed") from error
        return CoGetObject("winmgmts:\\\\.\\root\\wmi")

    async def brightness(self) -> int:
        def read() -> int:
            with _com():
                service = self._wmi()
                rows = list(service.ExecQuery("SELECT * FROM WmiMonitorBrightness"))  # type: ignore[attr-defined]
                if not rows:
                    raise CapabilityError("this display does not report its brightness")
                return int(rows[0].CurrentBrightness)

        return await asyncio.to_thread(read)

    async def set_brightness(self, percent: int) -> None:
        """Set panel brightness. Values outside 0 to 100 are clamped."""
        wanted = clamp(percent)

        def write() -> None:
            with _com():
                service = self._wmi()
                rows = list(service.ExecQuery("SELECT * FROM WmiMonitorBrightnessMethods"))  # type: ignore[attr-defined]
                if not rows:
                    raise CapabilityError("this display's brightness cannot be set from software")
                rows[0].WmiSetBrightness(0, wanted)

        await asyncio.to_thread(write)
        log.info("system.brightness_set", percent=wanted)


class WindowsMedia:
    """The `media` keys: play or pause, next, previous, stop.

    `keybd_event` rather than `SendInput`: media keys are system-wide and go to
    whichever application owns playback, which is what makes them work without
    Scout knowing what is playing.
    """

    async def press(self, key: str) -> None:
        code = MEDIA_KEYS.get(key)
        if code is None:
            raise CapabilityError(f"{key} is not a media key")

        def press_and_release() -> None:
            user32 = ctypes.windll.user32
            user32.keybd_event(code, 0, 0, 0)
            user32.keybd_event(code, 0, _KEYEVENTF_KEYUP, 0)

        await asyncio.to_thread(press_and_release)
        log.info("system.media_key", key=key)


class WindowsPower:
    """Locking, shutting down and restarting.

    Locking is `LockWorkStation`, which is what Windows+L does.

    Shutdown and restart go through `shutdown.exe`, the interface Windows
    documents for this, with the delay as an integer this module formats
    itself. No part of any argument reaches a shell: the arguments are a fixed
    list, `shell=False`, and the only variable is a number that has already
    been validated and is clamped again here. `04-security-privacy.md` §4's
    rule — no shell tool, LLM output never executed — is about what a *tool*
    may run; this is a fixed command with no text in it.
    """

    async def lock(self) -> None:
        def lock_now() -> None:
            if not ctypes.windll.user32.LockWorkStation():
                raise CapabilityError("Windows refused to lock the screen")

        await asyncio.to_thread(lock_now)
        log.info("system.locked")

    async def shutdown(self, delay_seconds: int) -> None:
        await self._shutdown_command("/s", delay_seconds, "shutdown")

    async def restart(self, delay_seconds: int) -> None:
        await self._shutdown_command("/r", delay_seconds, "restart")

    @staticmethod
    async def _shutdown_command(flag: str, delay_seconds: int, what: str) -> None:
        delay = clamp(delay_seconds, 0, MAX_DELAY_SECONDS)
        command = ["shutdown.exe", flag, "/t", str(delay)]

        def run() -> None:
            completed = subprocess.run(  # noqa: S603 - a fixed argument list, no shell, no text from anybody
                command,
                check=False,
                capture_output=True,
                shell=False,
                timeout=10,
            )
            if completed.returncode != 0:
                said = completed.stderr.decode(errors="replace").strip()
                raise CapabilityError(f"Windows refused to {what}: {said}")

        await asyncio.to_thread(run)
        log.info("system.power", action=what, delay_seconds=delay)
