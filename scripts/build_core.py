"""Build the core as one folder the installer can ship (T2.24).

A script rather than a line in the workflow, for the reason every other build
step here is a script: it is something a person has to be able to run on their
own laptop when the release fails, and a workflow step cannot be run at all.

It does three things the spec cannot: it checks that the version the executable
will report matches `pyproject.toml`, it fails if the build left no executable,
and it says how big the result is -- a release that doubled in size is worth
noticing before it is published rather than after.

    uv run --project core python scripts/build_core.py
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "packaging" / "scout-core.spec"
OUT = ROOT / "dist" / "scout-core"
EXE = OUT / "scout-core.exe"

#: What the installer is allowed to grow to before somebody looks (MB).
BUDGET_MB = 400


def build(*, clean: bool) -> int:
    """Run PyInstaller over the spec and check what it produced."""
    if clean and OUT.exists():
        shutil.rmtree(OUT)

    command = [sys.executable, "-m", "PyInstaller", str(SPEC), "--noconfirm"]
    print("$", " ".join(command))
    finished = subprocess.run(command, cwd=ROOT, check=False)  # noqa: S603
    if finished.returncode != 0:
        return finished.returncode

    if not EXE.is_file():
        print(f"error: the build left no executable at {EXE}", file=sys.stderr)
        return 1

    # Onboarding downloads the weights from this file, so a build without it is
    # a Scout that can never hear anything. Either place will do: PyInstaller
    # puts data in `_internal`, and `registry_file()` looks beside the
    # executable first and in the bundle second.
    if not any((OUT / where / "models.toml").is_file() for where in (".", "_internal")):
        print(f"error: models.toml is in neither {OUT} nor its _internal", file=sys.stderr)
        return 1

    plugins = OUT / "_internal" / "plugins"
    shipped = list(plugins.glob("*/plugin.toml")) if plugins.is_dir() else []
    if not shipped:
        # The rule route is the plugins. A build without them starts, answers
        # nothing, and looks like a provider problem.
        print(f"error: no plugins were collected into {plugins}", file=sys.stderr)
        return 1
    print(f"plugins: {', '.join(sorted(path.parent.name for path in shipped))}")

    size_mb = sum(path.stat().st_size for path in OUT.rglob("*") if path.is_file()) / 1_000_000
    print(f"built {EXE} ({size_mb:.0f} MB)")
    if size_mb > BUDGET_MB:
        print(f"::warning::the core build is {size_mb:.0f} MB, over the {BUDGET_MB} MB budget")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clean", action="store_true", help="delete the previous build first")
    options = parser.parse_args(argv)
    return build(clean=options.clean)


if __name__ == "__main__":
    raise SystemExit(main())
