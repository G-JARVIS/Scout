"""Run the built core and ask it which plugins it loaded (T2.55).

`build_core.py` checks that the plugin folders are in the build. That is not the
same as the core finding them, importing them and loading them, and a core that
does not looks fine from outside: it starts, connects, and answers nothing.

So this starts the executable the way the shell does -- a token in its
environment, its port read from stdout, the installed web view's origin on the
connection -- and passes only if every plugin in `plugins/` comes back loaded,
as one Scout shipped. That a first connection is told its setup status is
checked on the way past, because onboarding cannot begin without it.

Nothing on this machine is touched. The profile is a temporary folder, and the
keyring is one that stores nothing, so no key is read from Credential Manager
and none is left there.

    uv run --project core python scripts/smoke_core.py
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

from websockets.exceptions import WebSocketException
from websockets.sync.client import ClientConnection, connect
from websockets.typing import Origin

from scout.ipc.messages import Hello, HelloPayload, PluginsRescan
from scout.ipc.server import PORT_LINE, SHELL_ORIGIN, TOKEN_VARIABLE

ROOT = Path(__file__).resolve().parent.parent
EXE = ROOT / "dist" / "scout-core" / "scout-core.exe"

#: How long the core has to announce its port, and then to answer. A cold start
#: on a CI runner unpacks nothing but does load the speech stack from disk.
TIMEOUT_S = 60.0


class SmokeError(Exception):
    """The build does not work, and `args[0]` says how."""


def shipped_plugins() -> set[str]:
    """The ids a build has to load: every plugin folder in the repository."""
    return {path.parent.name for path in (ROOT / "plugins").glob("*/plugin.toml")}


def problems(listed: list[Mapping[str, Any]], expected: set[str]) -> list[str]:
    """What is wrong with a `plugins.listed` payload, one line each."""
    rows = {str(row["plugin_id"]): row for row in listed}
    found = [f"{name} was not found" for name in sorted(expected - rows.keys())]
    for name, row in sorted(rows.items()):
        if row["source"] != "builtin":
            found.append(f"{name} was loaded from outside the build")
        elif row["state"] != "loaded":
            found.append(f"{name} is {row['state']}: {row['problem'] or 'no reason given'}")
    return found


@dataclass(frozen=True, slots=True)
class Running:
    """A core that has announced its port, in a profile of its own."""

    process: subprocess.Popen[str]
    port: int
    token: str

    @contextmanager
    def shell(self) -> Iterator[ClientConnection]:
        """The connection the installed shell would make."""
        try:
            with connect(
                f"ws://127.0.0.1:{self.port}/ipc", origin=Origin(SHELL_ORIGIN), open_timeout=10
            ) as shell:
                yield shell
        except (OSError, WebSocketException) as error:
            raise SmokeError(f"the core refused the shell's connection: {error}") from error


@contextmanager
def running(command: Sequence[str], *, models: Path | None = None) -> Iterator[Running]:
    """Start a core the way the shell does, and end it whatever happens.

    Args:
        command: What to run.
        models: A folder of installed models for the core to find. None starts it the
            way a new user does, before anything is downloaded.
    """
    token = secrets.token_hex(32)
    # The core opens its database in here and Windows will not delete an open
    # file, so the process is gone before the folder is.
    with tempfile.TemporaryDirectory(prefix="scout-smoke-", ignore_cleanup_errors=True) as profile:
        if models is not None:
            _lend(models, Path(profile) / "local" / "Scout" / "models")
        environment = {
            **os.environ,
            TOKEN_VARIABLE: token,
            "APPDATA": str(Path(profile) / "roaming"),
            "LOCALAPPDATA": str(Path(profile) / "local"),
            "PYTHON_KEYRING_BACKEND": "keyring.backends.null.Keyring",
        }
        core = subprocess.Popen(  # noqa: S603 - the build this script was pointed at
            list(command),
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        try:
            assert core.stdout is not None  # noqa: S101 - PIPE was asked for
            yield Running(core, _port(core.stdout), token)
        finally:
            core.kill()
            core.wait(timeout=10)


def _lend(models: Path, to: Path) -> None:
    """Put the same files in a second folder. Deleting that one leaves the first."""
    for source in models.rglob("*"):
        if source.is_file():
            target = to / source.relative_to(models)
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(source, target)
            except OSError:  # another drive
                shutil.copyfile(source, target)


def ask(exe: Path, *, models: Path | None = None) -> list[Mapping[str, Any]]:
    """Start the core, connect as the shell does, and return its plugin list."""
    with running([str(exe)], models=models) as core, core.shell() as shell:
        return _plugins(shell, core.token)


def _port(stdout: IO[str]) -> int:
    """Read the port line, without waiting for ever for one that never comes."""
    lines: queue.Queue[str | None] = queue.Queue()

    def read() -> None:
        # To the end, not to the port line: a pipe nobody empties fills up and
        # stops the process writing to it.
        for line in stdout:
            lines.put(line)
        lines.put(None)

    threading.Thread(target=read, daemon=True).start()
    deadline = time.monotonic() + TIMEOUT_S
    while True:
        try:
            line = lines.get(timeout=max(0.0, deadline - time.monotonic()))
        except queue.Empty:
            raise SmokeError(f"the core announced no port within {TIMEOUT_S:.0f} s") from None
        if line is None:
            raise SmokeError("the core exited before it announced a port")
        if line.startswith(f"{PORT_LINE}="):
            return int(line.partition("=")[2])


def hello(token: str) -> str:
    """The first frame a shell sends."""
    payload = HelloPayload(token=token, client="desktop-shell", client_version="0")
    return Hello(payload=payload).model_dump_json()


def _plugins(shell: ClientConnection, token: str) -> list[Mapping[str, Any]]:
    """Say hello, ask for the plugins, and wait for both answers."""
    shell.send(hello(token))
    shell.send(PluginsRescan().model_dump_json())

    listed: list[Mapping[str, Any]] | None = None
    seen: list[str] = []
    deadline = time.monotonic() + TIMEOUT_S
    while listed is None or "setup.status" not in seen:
        try:
            frame = json.loads(shell.recv(timeout=max(0.0, deadline - time.monotonic())))
        except TimeoutError:
            raise SmokeError(f"the core only ever sent {seen or 'nothing'}") from None
        seen.append(frame["type"])
        if frame["type"] == "plugins.listed":
            listed = frame["payload"]["plugins"]
    print(f"received: {', '.join(seen)}")
    return listed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the built core and check its plugins")
    parser.add_argument("exe", type=Path, nargs="?", default=EXE, help="the core to run")
    parser.add_argument("--models", type=Path, help="installed speech models to start it with")
    options = parser.parse_args(argv)
    exe = options.exe

    expected = shipped_plugins()
    if exe.is_file():
        try:
            wrong = problems(ask(exe, models=options.models), expected)
        except SmokeError as error:
            wrong = [str(error)]
    else:
        wrong = [f"there is no core at {exe}; run scripts/build_core.py first"]

    for problem in wrong:
        print(f"::error::{problem}", file=sys.stderr)
    if wrong:
        return 1
    print(f"loaded from the build: {', '.join(sorted(expected))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
