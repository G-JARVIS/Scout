"""Which C++ runtime the built core carries (T3.39).

PyInstaller takes `msvcp140.dll` from the first folder on `PATH` that has one. That
was a Java folder with 14.29, older than the speech engine needs, and the built core
stopped with an access violation at the start. Windows' own copy is the installed
redistributable, which later versions only add to, so the build packs that one.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path, PureWindowsPath

RUNTIME = ("msvcp140", "vcruntime140", "concrt140", "vcomp140")

#: PyInstaller's `(name in the build, file to copy, kind)`.
Entry = tuple[str, str, str]


def windows_folder() -> Path:
    return Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32"


def current_runtime(binaries: Iterable[Entry], system: Path | None = None) -> list[Entry]:
    """The collected binaries, with the shared runtime taken from Windows.

    Only the files at the top of the build. A package's own copy, in its own folder
    under its own name, is the one it was built against.

    Raises:
        FileNotFoundError: This machine has no such runtime to pack. A build that
            went on would carry whatever `PATH` offered.
    """
    system = system or windows_folder()
    packed = []
    for name, source, kind in binaries:
        if len(PureWindowsPath(name).parts) == 1 and name.lower().startswith(RUNTIME):
            current = system / name
            if not current.is_file():
                raise FileNotFoundError(f"no {name} in {system}: install the C++ redistributable")
            packed.append((name, str(current), kind))
        else:
            packed.append((name, source, kind))
    return packed
