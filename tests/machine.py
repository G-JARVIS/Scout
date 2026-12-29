"""Keeps the test suite off the machine it runs on.

Scout's whole purpose is to act on the user's own laptop, so a test that builds
the core with its real capabilities *does* that: it opens Notepad, starts a
video, moves the volume. One did, for weeks, on every run. Nothing failed,
because nothing was wrong -- the applications opened.

So the calls themselves are replaced, for every suite, before any test is
collected. Two things follow from how Scout is built:

- **The refusal is at the operating system, not at Scout's own classes.** A new
  capability, or a test that reaches `subprocess` by itself, meets the same wall
  without anybody remembering to extend a list of classes.
- **Raising is not enough.** The plugin host turns a tool's exception into a
  sentence for the user, so a blocked launch inside a turn would be a passing
  test. Every attempt is written down, and the fixture in `tests/conftest.py`
  fails the test that made it.

A test that has to touch the machine says so with `@pytest.mark.real_machine`.
"""

from __future__ import annotations

import ctypes
import importlib
import os
import subprocess
import sys
import webbrowser
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import PureWindowsPath
from typing import Any, NoReturn

import mss
import pytest

from scout.capabilities.system import WindowsAudio, WindowsDisplay

MARKER = "real_machine"

NATIVE = frozenset(
    {
        # Typing, media keys and the pointer.
        "SendInput",
        "keybd_event",
        "mouse_event",
        "SetCursorPos",
        # Moving the developer to another window.
        "SetForegroundWindow",
        # The clipboard, read or written: what is on it belongs to the developer.
        "OpenClipboard",
        "SetClipboardData",
        "EmptyClipboard",
        # Locking, signing out, shutting down.
        "LockWorkStation",
        "ExitWindowsEx",
        "InitiateSystemShutdownW",
        "InitiateSystemShutdownExW",
        "SetSuspendState",
        # Starting a program without `subprocess`.
        "ShellExecuteA",
        "ShellExecuteW",
        "ShellExecuteExW",
        "WinExec",
        "CreateProcessW",
        # Deleting through the shell.
        "SHFileOperationW",
        "SHEmptyRecycleBinW",
    }
)
"""Windows calls no test may make, by name, in any DLL."""

FILE_OPERATION = "{3AD05575-8857-4850-9277-11B85BDB8E09}"
"""The COM class Explorer moves, copies and recycles files with."""

PROGRAMS = frozenset({"icacls", "python", PureWindowsPath(sys.executable).stem.lower()})
"""The only programs a test may start: file permissions on a temporary folder,
and this interpreter running one of the repository's own scripts."""


class TouchedTheMachineError(AssertionError):
    """A test tried to act on the computer it is running on."""


class Blocked:
    """Stands where a call that changes the machine was.

    An object rather than a function, so that a test can ask whether a name is
    blocked without calling it, and so that ctypes code can still set
    `argtypes` on it.
    """

    def __init__(self, guard: MachineGuard, what: str, real: Callable[..., Any] | None) -> None:
        self._guard = guard
        self._what = what
        self._real = real

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        if self._real is None or not self._guard.lifted:
            self._guard.refuse(self._what)
        return self._real(*args, **kwargs)


class _ReadOnlyEndpoint:
    """The real volume interface, which may be asked and may not be told."""

    def __init__(self, guard: MachineGuard, endpoint: object) -> None:
        self._guard = guard
        self._endpoint = endpoint

    def __getattr__(self, name: str) -> Any:
        real = getattr(self._endpoint, name)
        return real if name.startswith("Get") else Blocked(self._guard, f"volume: {name}", real)


class MachineGuard:
    """Replaces the calls, and remembers which of them were attempted."""

    def __init__(self) -> None:
        self.attempts: list[str] = []
        self.lifted = False
        self._patch = pytest.MonkeyPatch()

    def refuse(self, what: str) -> NoReturn:
        self.attempts.append(what)
        raise TouchedTheMachineError(
            f"a test tried to act on this computer ({what}); fake the capability, "
            f"or mark the test @pytest.mark.{MARKER}"
        )

    def install(self) -> None:
        for owner, name in (
            (os, "startfile"),
            (os, "system"),
            (webbrowser, "open"),
            (mss, "mss"),
        ):
            self._replace(owner, name)
        self._browser()
        self._sound()
        self._processes()
        self._native()
        self._shell_files()

        endpoint = WindowsAudio._endpoint
        self._patch.setattr(
            WindowsAudio,
            "_endpoint",
            staticmethod(
                lambda: endpoint() if self.lifted else _ReadOnlyEndpoint(self, endpoint())
            ),
        )
        self._patch.setattr(
            WindowsDisplay, "_wmi", staticmethod(Blocked(self, "brightness", WindowsDisplay._wmi))
        )

    def uninstall(self) -> None:
        self._patch.undo()

    @contextmanager
    def around(self, *, allowed: bool) -> Iterator[None]:
        """One test: let it through if it is marked, and end as it began."""
        self.lifted = allowed
        try:
            yield
        finally:
            self.lifted = False
            self._forget_native()

    def taken(self) -> list[str]:
        """What was attempted since this was last asked."""
        attempts, self.attempts = self.attempts, []
        return attempts

    def _replace(self, owner: Any, name: str) -> None:
        # Not every name exists off Windows; there is nothing to block there.
        real = getattr(owner, name, None)
        if real is not None:
            label = f"{getattr(owner, '__name__', owner)}.{name}"
            self._patch.setattr(owner, name, Blocked(self, label, real))

    def _browser(self) -> None:
        """Playwright starts a driver and then Edge."""
        from playwright import async_api  # noqa: PLC0415 - only the guard needs it here

        self._replace(async_api, "async_playwright")

    def _sound(self) -> None:
        """The speakers and the microphone."""
        try:
            import sounddevice  # noqa: PLC0415 - a machine without PortAudio has none to block
        except (ImportError, OSError):
            return
        for name in ("OutputStream", "RawOutputStream", "InputStream", "RawInputStream", "play"):
            self._replace(sounddevice, name)

    def _processes(self) -> None:
        """Every way to start a program goes through `Popen`, asyncio's included."""
        real = subprocess.Popen.__init__
        guard = self

        def start(self: subprocess.Popen[Any], args: Any, *rest: Any, **options: Any) -> None:
            first = args if isinstance(args, str | bytes | os.PathLike) else args[0]
            program = os.fsdecode(first)
            stem = PureWindowsPath(program).stem.lower()
            if not guard.lifted and (options.get("shell") or stem not in PROGRAMS):
                guard.refuse(f"started {program}")
            real(self, args, *rest, **options)

        self._patch.setattr(subprocess.Popen, "__init__", start)

    def _shell_files(self) -> None:
        """The Recycle Bin, which is reached through COM and not by name."""
        try:
            comtypes: Any = importlib.import_module("comtypes")
        except ImportError:
            return
        real = comtypes.CoCreateInstance
        guard = self

        def create(clsid: Any, *rest: Any, **options: Any) -> Any:
            if str(clsid).upper() == FILE_OPERATION and not guard.lifted:
                guard.refuse("changed files through the shell")
            return real(clsid, *rest, **options)

        self._patch.setattr(comtypes, "CoCreateInstance", create)

    def _native(self) -> None:
        """ctypes looks a function up once and keeps it, so the lookup is what
        is replaced, and anything already kept is forgotten."""
        look_up: Callable[[Any, str], Any] = ctypes.CDLL.__getattr__
        guard = self

        def guarded(self: ctypes.CDLL, name: str) -> Any:
            if name in NATIVE and not guard.lifted:
                return Blocked(guard, name, None)
            return look_up(self, name)

        self._patch.setattr(ctypes.CDLL, "__getattr__", guarded)
        self._forget_native()

    @staticmethod
    def _forget_native() -> None:
        loader = getattr(ctypes, "windll", None)
        for library in list(vars(loader).values()) if loader is not None else []:
            if isinstance(library, ctypes.CDLL):
                for name in NATIVE & vars(library).keys():
                    delattr(library, name)


MACHINE = MachineGuard()
"""The one guard. Installed from `tests/conftest.py`."""
