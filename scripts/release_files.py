"""The small files a release needs around its installer (T3.18, T3.20).

In a script and not in the workflow, so that the rules can be tested and so that a
person can run them when a release goes wrong. Only the standard library: the jobs
that use it hold a key or the right to publish, and run nothing else that was
downloaded.

    python scripts/release_files.py manifest --version 0.3.0 --installer x.exe \\
        --signature x.exe.sig --repository G-JARVIS/Scout --out latest.json
    python scripts/release_files.py notes --version 0.3.0
    python scripts/release_files.py channels --releases releases.json
    python scripts/release_files.py promotable --release release.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

ROOT = Path(__file__).resolve().parent.parent
CHANGELOG = ROOT / "CHANGELOG.md"

MANIFEST: Final = "latest.json"
"""What the updater reads. The same file for beta and stable: a release is promoted,
never rebuilt."""

PLATFORM: Final = "windows-x86_64"
IN_BETA: Final = timedelta(days=7)
"""`07-quality.md` §6: a clean week in beta before everyone gets it."""


class NotReadyError(Exception):
    """Why something may not be released, for the person releasing it."""


def as_numbers(version: str) -> tuple[int, int, int]:
    """`v0.3.0` as numbers, so that 0.10.0 comes after 0.9.0."""
    found = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version)
    if found is None:
        raise NotReadyError(f"{version} is not a version like 0.3.0")
    major, minor, patch = found.groups()
    return int(major), int(minor), int(patch)


def notes(version: str, changelog: str) -> str:
    """What changed in this version, from CHANGELOG.md."""
    as_numbers(version)
    found = re.search(
        rf"^## {re.escape(version)}\b[^\n]*\n(.*?)(?=^## |\Z)", changelog, re.MULTILINE | re.DOTALL
    )
    text = "" if found is None else found.group(1).strip()
    if not text:
        raise NotReadyError(f"CHANGELOG.md says nothing about {version}")
    return text


def manifest(
    *, version: str, installer: str, signature: str, repository: str, what_changed: str
) -> dict[str, object]:
    """The manifest for one release.

    The address is worked out and not taken from anywhere: it is the installer on
    this repository's release of this version.
    """
    as_numbers(version)
    if not signature.strip():
        raise NotReadyError("the installer has no signature")
    return {
        "version": version,
        "notes": what_changed,
        "pub_date": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "platforms": {
            PLATFORM: {
                "signature": signature.strip(),
                "url": f"https://github.com/{repository}/releases/download/v{version}/{installer}",
            }
        },
    }


def channels(releases: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """Which release each channel offers, by tag.

    Beta gets the highest version there is, promoted or not, so that somebody on it
    is never behind stable. A draft is offered to nobody, which is how a release is
    withdrawn.
    """
    ready = [
        release
        for release in releases
        if not release["draft"]
        and re.fullmatch(r"v\d+\.\d+\.\d+", release["tag_name"])
        and any(asset["name"] == MANIFEST for asset in release["assets"])
    ]

    def newest(some: list[Mapping[str, Any]]) -> dict[str, str]:
        return {"tag": max((r["tag_name"] for r in some), key=as_numbers)} if some else {}

    found = {
        "beta": newest(ready),
        "stable": newest([release for release in ready if not release["prerelease"]]),
    }
    return {channel: tag["tag"] for channel, tag in found.items() if tag}


def check_promotable(release: Mapping[str, Any], now: datetime) -> None:
    """Refuse a release that has not had its week in beta.

    Raises:
        NotReadyError: Why not.
    """
    if release["draft"]:
        raise NotReadyError("it is still a draft: nobody has used it")
    if not release["prerelease"]:
        raise NotReadyError("it is not in beta, so there is nothing to promote")
    since = datetime.fromisoformat(release["published_at"])
    if now - since < IN_BETA:
        raise NotReadyError(f"it has been in beta since {since:%d %B}, which is less than a week")
    if not any(asset["name"] == MANIFEST for asset in release["assets"]):
        raise NotReadyError(f"it has no {MANIFEST}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("manifest")
    make.add_argument("--version", required=True)
    make.add_argument("--installer", type=Path, required=True)
    make.add_argument("--signature", type=Path, required=True)
    make.add_argument("--repository", required=True)
    make.add_argument("--out", type=Path, required=True)
    say = commands.add_parser("notes")
    say.add_argument("--version", required=True)
    pick = commands.add_parser("channels")
    pick.add_argument("--releases", type=Path, required=True)
    ready = commands.add_parser("promotable")
    ready.add_argument("--release", type=Path, required=True)
    options = parser.parse_args(argv)

    try:
        if options.command == "manifest":
            made = manifest(
                version=options.version,
                installer=options.installer.name,
                signature=options.signature.read_text(encoding="utf-8"),
                repository=options.repository,
                what_changed=notes(options.version, CHANGELOG.read_text(encoding="utf-8")),
            )
            options.out.write_text(json.dumps(made, indent=2) + "\n", encoding="utf-8")
        elif options.command == "notes":
            print(notes(options.version, CHANGELOG.read_text(encoding="utf-8")))
        elif options.command == "channels":
            releases = json.loads(options.releases.read_text(encoding="utf-8"))
            for channel, tag in channels(releases).items():
                print(channel, tag)
        else:
            check_promotable(
                json.loads(options.release.read_text(encoding="utf-8")), datetime.now(UTC)
            )
    except NotReadyError as reason:
        print(f"::error::{reason}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
