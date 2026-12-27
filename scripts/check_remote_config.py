"""Look over the remote config before it is signed (`07-quality.md` §9, T3.19).

The app ignores what it does not know, which is right for a file read by every
version of Scout and wrong for the person writing it: a misspelt plugin would block
nothing and say nothing. So here everything unknown is an error, and the serial has
to have gone up, because the app refuses a file whose serial did not.

    uv run --project core python scripts/check_remote_config.py --signed old.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from scout.remote import DEFAULTS, FLAGS, MOST_CHARACTERS, RemoteConfig, read
from scout.version import as_numbers, core_version

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "remote.json"


def problems(text: str, signed: str | None, plugins: set[str]) -> list[str]:
    """What is wrong with `text`, or nothing."""
    config = read(text)
    if config is DEFAULTS:
        return [f"it cannot be read, or is over {MOST_CHARACTERS} characters"]

    fields = json.loads(text)
    found = [
        f"{name} is not a field the app reads"
        for name in fields
        if name not in RemoteConfig.model_fields
    ]
    found += [
        f"{name} is not a feature that can be switched off"
        for name in fields.get("flags", {})
        if name not in FLAGS
    ]
    found += [f"there is no plugin called {name}" for name in config.blocked if name not in plugins]
    if config.minimum_version is not None and as_numbers(config.minimum_version) > as_numbers(
        core_version()
    ):
        found.append(
            f"it asks for {config.minimum_version}, and this checkout is only {core_version()}"
        )
    if signed is not None and config.serial <= read(signed).serial:
        found.append(f"the serial has to be higher than {read(signed).serial}")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--signed", type=Path, help="the copy that was signed last")
    options = parser.parse_args(argv)

    signed = options.signed
    found = problems(
        CONFIG.read_text(encoding="utf-8"),
        signed.read_text(encoding="utf-8") if signed is not None and signed.is_file() else None,
        {path.parent.name for path in (ROOT / "plugins").glob("*/plugin.toml")},
    )
    for problem in found:
        print(f"::error::config/remote.json: {problem}", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
