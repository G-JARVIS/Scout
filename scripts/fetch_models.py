"""Download the models Scout needs, and refuse anything unverified (T1.2).

`04-security-privacy.md` treats a model file as a supply-chain dependency
(LLM03), so this script is deliberately unhelpful in one way: it will not
download an entry whose `sha256` is empty, and it deletes a file whose digest
does not match. A model is code that runs on the user's machine; "probably the
right file" is not a standard.

Models land in %LOCALAPPDATA%\\Scout\\models, beside the rest of the heavy
per-user data (`06-data-model.md` §1), not in the repository.

Usage:
    python scripts/fetch_models.py                 # everything in models.toml
    python scripts/fetch_models.py silero_vad      # one entry
    python scripts/fetch_models.py --check         # verify what is installed
    python scripts/fetch_models.py NAME --pin      # print the digest of a
                                                   # download, for review
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from scout.models import (
    CHUNK,
    TIMEOUT_SECONDS,
    DownloadError,
    Model,
    destination,
    digest_of,
    load_registry,
    probe,
    registry_file,
    verify,
)
from scout.models import fetch as fetch_model

__all__ = [
    "CHUNK",
    "REGISTRY",
    "TIMEOUT_SECONDS",
    "Model",
    "destination",
    "digest_of",
    "download",
    "load_registry",
    "main",
    "verify",
]

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
REGISTRY = registry_file()


def download(model: Model, path: Path, *, pin_only: bool = False) -> int:
    """Fetch the file, verify it, and delete it if it does not match.

    Returns a process exit code. The fetching itself is `scout.models.fetch`:
    the core downloads models during onboarding (T2.41), and two copies of
    "refuse anything unverified" would be one copy too many. What stays here is
    the part that is only a command line -- printing, and `--pin`, which exists
    so that a person can look at a file before its digest is committed.
    """
    if pin_only:
        return _pin(model, path)

    print(f"{model.name}: downloading {model.url}")
    try:
        installed = fetch_model(model, path)
    except DownloadError as problem:
        print(f"{problem}", file=sys.stderr)
        return 1
    print(f"{model.name}: installed at {installed} ({installed.stat().st_size} bytes)")
    return 0


def _pin(model: Model, path: Path) -> int:
    """Download to a scratch file, print its digest, and keep nothing."""
    print(f"{model.name}: downloading {model.url}")
    try:
        found, size = probe(model, path.with_suffix(path.suffix + ".pin"))
    except DownloadError as problem:
        print(f"{problem}", file=sys.stderr)
        return 1
    print(f"{model.name}: {size} bytes, sha256 = {found}")
    print("Check the source, then put that digest in models.toml.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download Scout's models.")
    parser.add_argument(
        "names",
        nargs="*",
        help="Entries from models.toml; default is every entry the app needs.",
    )
    parser.add_argument(
        "--all", action="store_true", help="Include optional entries such as test fixtures."
    )
    parser.add_argument("--check", action="store_true", help="Verify installed files only.")
    parser.add_argument("--pin", action="store_true", help="Print a download's digest.")
    arguments = parser.parse_args(argv)

    registry = load_registry()
    unknown = [name for name in arguments.names if name not in registry]
    if unknown:
        parser.error(f"not in models.toml: {', '.join(unknown)}")

    # With no names, everything the app itself needs. An optional entry — a test
    # fixture, or a model most users never load — is fetched only when asked for
    # by name, so nobody downloads a test recording to use Scout.
    wanted = [registry[name] for name in arguments.names] or [
        model for model in registry.values() if arguments.all or not model.optional
    ]
    if arguments.pin and len(wanted) != 1:
        parser.error("--pin takes exactly one model name")

    failures = 0
    for model in wanted:
        path = destination(model)
        if arguments.check:
            problem = verify(model, path)
            if problem == "missing" and model.optional:
                print(f"{model.name}: not installed (optional)")
                continue
            print(f"{model.name}: {problem or 'ok'}")
            failures += bool(problem)
            continue

        if not arguments.pin and verify(model, path) is None:
            print(f"{model.name}: already installed and verified")
            continue

        failures += download(model, path, pin_only=arguments.pin)

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
