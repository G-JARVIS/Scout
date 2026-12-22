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
import hashlib
import sys
import tomllib
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from scout.config import app_paths

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
REGISTRY = REPOSITORY_ROOT / "models.toml"
CHUNK: Final = 1024 * 64
TIMEOUT_SECONDS: Final = 120


@dataclass(frozen=True, slots=True)
class Model:
    name: str
    file: str
    url: str
    sha256: str
    expected_bytes: int
    optional: bool = False
    """Fetched only when named: a test fixture, or a model most users never use."""

    @property
    def pinned(self) -> bool:
        return len(self.sha256) == 64  # noqa: PLR2004 - a SHA-256 in hex


def load_registry(path: Path = REGISTRY) -> dict[str, Model]:
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    return {
        name: Model(
            name=name,
            file=str(entry["file"]),
            url=str(entry["url"]),
            sha256=str(entry.get("sha256", "")).lower(),
            expected_bytes=int(entry.get("bytes", 0)),
            optional=bool(entry.get("optional", False)),
        )
        for name, entry in raw.items()
    }


def digest_of(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            sha.update(chunk)
    return sha.hexdigest()


def destination(model: Model) -> Path:
    return app_paths().models_dir / model.file


def verify(model: Model, path: Path) -> str | None:
    """Return a reason the file is unacceptable, or None if it is fine."""
    if not path.is_file():
        return "missing"
    if model.expected_bytes and path.stat().st_size != model.expected_bytes:
        return f"is {path.stat().st_size} bytes, expected {model.expected_bytes}"
    if not model.pinned:
        return "has no pinned digest in models.toml"
    found = digest_of(path)
    if found != model.sha256:
        return f"has digest {found}, expected {model.sha256}"
    return None


def download(model: Model, path: Path, *, pin_only: bool = False) -> int:
    """Fetch the file, verify it, and delete it if it does not match.

    Returns a process exit code.
    """
    if not model.pinned and not pin_only:
        print(
            f"{model.name} has no digest in models.toml. Nothing is downloaded until one "
            f"is pinned: run this with --pin, check the file, then commit the digest.",
            file=sys.stderr,
        )
        return 1

    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(path.suffix + ".part")
    print(f"{model.name}: downloading {model.url}")

    request = urllib.request.Request(  # noqa: S310 - the URL comes from models.toml
        model.url,
        headers={"User-Agent": "scout-model-fetch"},
    )
    if not model.url.startswith("https://"):
        print(f"{model.name}: only https URLs are fetched", file=sys.stderr)
        return 1

    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
        partial.write_bytes(response.read())

    found = digest_of(partial)
    size = partial.stat().st_size

    if pin_only:
        partial.unlink()
        print(f"{model.name}: {size} bytes, sha256 = {found}")
        print("Check the source, then put that digest in models.toml.")
        return 0

    if found != model.sha256 or (model.expected_bytes and size != model.expected_bytes):
        partial.unlink()
        print(
            f"{model.name}: downloaded file does not match models.toml "
            f"({size} bytes, sha256 {found}). Deleted.",
            file=sys.stderr,
        )
        return 1

    partial.replace(path)
    print(f"{model.name}: installed at {path} ({size} bytes)")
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
