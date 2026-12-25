"""Starting Scout when the user signs in (F16, T2.40).

A voice assistant nobody remembers to launch is a voice assistant nobody uses.
Windows offers several ways to do this and only one of them fits Scout's rules.

- **Task Scheduler, per user, `/RL LIMITED`.** What this module writes.
  Registered under the signed-in account, runs without elevation, and is
  visible and removable in a UI the user already has. `04-security-privacy.md`:
  "Scout never runs as administrator and never asks for elevation."
- The `Run` registry key would work and is invisible: nothing in Windows'
  own UI shows the user what it is or lets them reason about it.
- A Startup-folder shortcut is visible but cannot say "only after the network
  is up" or "stop if the machine goes on battery", and is silently dropped by
  some cleanup tools.
- A Windows service needs administrator rights to install. Out of the question.

The entry is written by `schtasks`, which every Windows install has, rather
than by a COM interface, because the XML is reviewable and the command is one
the user can run themselves to see what Scout did.

Two facts are kept apart on purpose: `settings.start_at_login` is what the user
asked for, and `state()` is what Windows actually has. They can disagree -- a
user may delete the task, or a disk image may carry the setting to a machine
where the task was never written -- and a Scout that assumed they agreed would
quietly stop starting.
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Final, Protocol

from scout.log import get_logger

__all__ = [
    "TASK_NAME",
    "Autostart",
    "AutostartError",
    "State",
]

log = get_logger(__name__)

TASK_NAME: Final = "Scout"
"""What the entry is called in Task Scheduler.

Plain, because the user is the one who reads it. Under the per-user root, so
it never appears beside Windows' own tasks.
"""

TIMEOUT_S: Final = 20.0
"""`schtasks` is local and fast; 20 s means it hung, not that it is slow."""


class Runner(Protocol):
    """Runs `schtasks` and reports what it said.

    Injected so that a test asserts the exact arguments Scout passes Windows
    rather than registering a real task on the machine running the tests.
    """

    async def __call__(self, arguments: tuple[str, ...]) -> tuple[int, str, str]: ...


class State(StrEnum):
    """What Windows has, not what the settings say."""

    REGISTERED = "registered"
    ABSENT = "absent"
    UNSUPPORTED = "unsupported"
    """Not Windows, or `schtasks` is missing: nothing to register."""


class AutostartError(RuntimeError):
    """`schtasks` refused, and its message is in `args[0]`."""


@dataclass(frozen=True, slots=True)
class Entry:
    """What would be registered, so it can be shown before it is written."""

    name: str
    command: str
    arguments: str

    @property
    def runs(self) -> str:
        """The one line a user sees in Task Scheduler's Actions column."""
        return f"{self.command} {self.arguments}".strip()


class Autostart:
    """Reads and writes Scout's per-user logon entry."""

    def __init__(
        self,
        *,
        executable: Path | None = None,
        arguments: str = "",
        name: str = TASK_NAME,
        run: Runner | None = None,
    ) -> None:
        """
        Args:
            executable: What Windows should start. Defaults to the running
                interpreter, which is the packaged `scout.exe` in a build and
                `python.exe` in a checkout -- correct in both, which is why it
                is read rather than configured.
            arguments: What to pass it. A checkout needs `-m scout`; the
                packaged build needs nothing.
            name: The task's name. Tests use their own so that running them
                never touches the developer's own entry.
            run: What runs `schtasks`. The default is the real thing.
        """
        self._executable = executable or Path(sys.executable)
        self._arguments = arguments
        self._name = name
        self._run: Runner | None = run

    @property
    def entry(self) -> Entry:
        """What `enable()` would register."""
        return Entry(name=self._name, command=str(self._executable), arguments=self._arguments)

    @property
    def supported(self) -> bool:
        """Whether this machine has what the module needs."""
        return sys.platform == "win32" and shutil.which("schtasks") is not None

    async def state(self) -> State:
        """Whether Windows has the entry right now."""
        if not self.supported:
            return State.UNSUPPORTED
        code, _, _ = await self._schtasks("/Query", "/TN", self._name)
        return State.REGISTERED if code == 0 else State.ABSENT

    async def enable(self) -> State:
        """Register the logon entry, replacing any entry of the same name.

        `/RL LIMITED` is the whole point: the task runs with the user's own
        rights, so a Scout started this way can do no more than a Scout the
        user started themselves.

        Raises:
            AutostartError: `schtasks` refused. The message is Windows' own,
                because a guess at what it meant would be worse.
        """
        if not self.supported:
            raise AutostartError("starting at login needs Windows' task scheduler")
        entry = self.entry
        code, out, err = await self._schtasks(
            "/Create",
            "/F",
            "/SC",
            "ONLOGON",
            "/RL",
            "LIMITED",
            "/TN",
            self._name,
            "/TR",
            f'"{entry.command}" {entry.arguments}'.strip(),
        )
        if code != 0:
            raise AutostartError(_said(err, out))
        log.info("autostart.registered", task=self._name)
        return State.REGISTERED

    async def disable(self) -> State:
        """Remove the entry. Removing one that is not there is not an error."""
        if not self.supported:
            return State.UNSUPPORTED
        code, out, err = await self._schtasks("/Delete", "/F", "/TN", self._name)
        if code != 0 and await self.state() is State.REGISTERED:
            raise AutostartError(_said(err, out))
        log.info("autostart.removed", task=self._name)
        return State.ABSENT

    async def apply(self, *, wanted: bool) -> State:
        """Make Windows agree with the setting, and say what it ended up as.

        This is what runs at start-up: the setting travels in `config.toml` and
        the task does not, so a machine restored from a backup has the setting
        and no entry until something notices.
        """
        if not self.supported:
            return State.UNSUPPORTED
        now = await self.state()
        if wanted and now is State.ABSENT:
            return await self.enable()
        if not wanted and now is State.REGISTERED:
            return await self.disable()
        return now

    async def _schtasks(self, *arguments: str) -> tuple[int, str, str]:
        """Run `schtasks` and hand back what it said."""
        if self._run is not None:
            return await self._run(arguments)
        return await asyncio.to_thread(_call, arguments)


def _call(arguments: tuple[str, ...]) -> tuple[int, str, str]:
    """`schtasks` with a timeout, because every external call gets one."""
    try:
        done = subprocess.run(  # noqa: S603 - a fixed program, arguments never from a model
            ["schtasks", *arguments],  # noqa: S607 - resolved by PATH, which is Windows' own
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return 1, "", f"schtasks did not answer within {TIMEOUT_S:.0f} seconds"
    except OSError as error:
        return 1, "", str(error)
    return done.returncode, done.stdout.strip(), done.stderr.strip()


def _said(err: str, out: str) -> str:
    """Windows' complaint, wherever it put it."""
    return err or out or "schtasks refused and said nothing"
