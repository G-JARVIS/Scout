"""Starting Scout when the user signs in (F16, T2.40).

A voice assistant nobody remembers to launch is a voice assistant nobody uses.
Windows offers several ways to do this and only one of them fits Scout's rules.

- **Task Scheduler, per user, least privilege.** What this module writes.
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
the user can run themselves to see what Scout did. It is given a definition
(`/XML`) and not a list of switches, because `/SC ONLOGON` means *anybody's*
sign-in: Windows keeps that for administrators and refuses it to everyone else.
A trigger that names the user is theirs to register, and only XML can name one.

What it starts is the **shell**. The core is the shell's sidecar and has no
token without it, so a core Windows started would exit at once (T2.55).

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
import tempfile
from enum import StrEnum
from pathlib import Path
from typing import Final, Protocol
from xml.sax.saxutils import escape

from scout.log import get_logger
from scout.store.acl import current_account

__all__ = [
    "SHELL_EXE",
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

SHELL_EXE: Final = "scout-desktop.exe"
"""The shell's executable, which the installer names after its crate."""

DEFINITION: Final = """\
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Starts Scout when you sign in.</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <UserId>{user}</UserId>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{user}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{command}</Command>
    </Exec>
  </Actions>
</Task>
"""
"""The entry, as Task Scheduler stores it.

`LeastPrivilege` is the whole point: Scout started this way can do no more than
Scout the user started themselves. The three settings undo defaults meant for
maintenance jobs, which do not start on battery and are stopped after 72 hours.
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
    """Not Windows, no `schtasks`, or no installed shell: nothing to register."""


class AutostartError(RuntimeError):
    """`schtasks` refused, and its message is in `args[0]`."""


class Autostart:
    """Reads and writes Scout's per-user logon entry."""

    def __init__(
        self,
        *,
        executable: Path | None,
        name: str = TASK_NAME,
        run: Runner | None = None,
    ) -> None:
        """
        Args:
            executable: The shell Windows should start, or None when there is
                no installed one, as in a checkout. Then nothing is registered
                and nothing is removed: the entry of that name, if there is
                one, belongs to an installed Scout.
            name: The task's name. Tests use their own so that running them
                never touches the developer's own entry.
            run: What runs `schtasks`. The default is the real thing.
        """
        self._executable = executable
        self._name = name
        self._run: Runner | None = run

    @property
    def supported(self) -> bool:
        """Whether this machine has what the module needs."""
        return (
            self._executable is not None
            and sys.platform == "win32"
            and shutil.which("schtasks") is not None
        )

    async def state(self) -> State:
        """Whether Windows has the entry right now."""
        if not self.supported:
            return State.UNSUPPORTED
        return State.ABSENT if await self._registered() is None else State.REGISTERED

    async def enable(self) -> State:
        """Register the logon entry, replacing any entry of the same name.

        Raises:
            AutostartError: `schtasks` refused. The message is Windows' own,
                because a guess at what it meant would be worse.
        """
        if not self.supported:
            raise AutostartError(
                "starting at login needs an installed Scout and Windows' task scheduler"
            )
        user = current_account()
        if user is None:
            raise AutostartError("Windows did not say who is signed in")
        definition = DEFINITION.format(user=escape(user), command=self._command)
        # `schtasks` reads the definition from a file and from nowhere else.
        with tempfile.TemporaryDirectory(prefix="scout-") as folder:
            path = Path(folder) / "logon.xml"
            await asyncio.to_thread(path.write_text, definition, encoding="utf-16")
            code, out, err = await self._schtasks(
                "/Create", "/F", "/TN", self._name, "/XML", str(path)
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
        and no entry until something notices. An entry that starts something
        else -- an earlier build's, or an install that has moved -- is as good
        as none, and is replaced.
        """
        if not self.supported:
            return State.UNSUPPORTED
        registered = await self._registered()
        if not wanted:
            return State.ABSENT if registered is None else await self.disable()
        if registered is None or f"<Command>{self._command}</Command>" not in registered:
            return await self.enable()
        return State.REGISTERED

    @property
    def _command(self) -> str:
        """What the entry starts, as it is written in the definition."""
        return escape(str(self._executable))

    async def _registered(self) -> str | None:
        """The definition Windows has under this name, or None."""
        code, out, _ = await self._schtasks("/Query", "/TN", self._name, "/XML")
        return out if code == 0 else None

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
            # What a console program writes to a pipe on Windows. A user name
            # outside it is read back wrong, which costs a rewrite and no more.
            encoding="oem",
            errors="replace",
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
