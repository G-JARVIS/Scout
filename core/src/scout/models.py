"""The model registry, and fetching what is missing (T1.2, T2.41).

`07-quality.md` §10: "Speech, voice and wake-word models are downloaded on
first run from **pinned URLs** and checked against **SHA-256 hashes**." That
was a script (`scripts/fetch_models.py`) and a developer running it. Onboarding
needs the same thing from inside the core, with progress to show, so the rules
live here and the script is a command-line front for them.

The rules are the unhelpful ones on purpose, because a model is code that runs
on the user's machine (LLM03 supply chain, `04-security-privacy.md` §3):

- an entry with no pinned digest is never downloaded;
- a download whose digest or size does not match is deleted, not kept;
- only `https` URLs are fetched.

`models.toml` is found beside the executable in a bundle and at the repository
root in a checkout, so the pinned list ships with the app rather than being
something the app trusts the internet for.
"""

from __future__ import annotations

import hashlib
import ssl
import sys
import tomllib
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import truststore

from scout.config import app_paths
from scout.log import get_logger

__all__ = [
    "CHUNK",
    "TIMEOUT_SECONDS",
    "DownloadError",
    "Model",
    "Progress",
    "destination",
    "digest_of",
    "fetch",
    "load_registry",
    "missing",
    "probe",
    "registry_file",
    "required",
    "verify",
]

log = get_logger(__name__)

CHUNK: Final = 1024 * 64
TIMEOUT_SECONDS: Final = 120
REGISTRY_NAME: Final = "models.toml"


class DownloadError(Exception):
    """A model could not be fetched, or did not match what was pinned."""


class ModelChangedError(Exception):
    """An installed model is not the file that was pinned."""


@dataclass(frozen=True, slots=True)
class Model:
    """One entry of `models.toml`."""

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


@dataclass(frozen=True, slots=True)
class Progress:
    """How far one model's download has got.

    `total` is the size `models.toml` pins rather than the one the server
    announces: a server that reports a different length is a server serving a
    different file, and the progress bar should not follow it.
    """

    name: str
    done_bytes: int
    total_bytes: int
    index: int
    of: int

    @property
    def fraction(self) -> float:
        """0.0 to 1.0 for this model, or 0.0 when nothing is pinned to divide by."""
        if self.total_bytes <= 0:
            return 0.0
        return min(1.0, self.done_bytes / self.total_bytes)


def registry_file() -> Path:
    """Where `models.toml` is on this installation.

    Beside the executable in a bundle, at the repository root in a checkout.
    Both are checked rather than one being inferred from `sys.frozen`, because
    a developer running a built core from the checkout is a normal thing to do
    while testing the installer.
    """
    candidates = [Path(sys.executable).resolve().parent / REGISTRY_NAME]
    bundled = getattr(sys, "_MEIPASS", "")
    if bundled:
        candidates.append(Path(str(bundled)) / REGISTRY_NAME)
    candidates.append(Path(__file__).resolve().parents[3] / REGISTRY_NAME)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[-1]


def load_registry(path: Path | None = None) -> dict[str, Model]:
    """Every entry of `models.toml`, by name."""
    source = path or registry_file()
    raw = tomllib.loads(source.read_text(encoding="utf-8"))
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


def required(registry: dict[str, Model] | None = None) -> list[Model]:
    """What Scout itself needs: everything but the optional test fixtures."""
    entries = registry if registry is not None else load_registry()
    return [model for model in entries.values() if not model.optional]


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


def refuse_if_changed(*paths: Path) -> None:
    """Raise if an installed model is no longer the file that was fetched.

    Called by each loader, on the files it is about to hand to native code. A
    path that is not one of Scout's own -- a wake word the user trained -- has
    nothing to be compared with and is let through, and so is a file that is
    not there: the loader says that better.

    Args:
        paths: Model files, or folders that hold them.

    Raises:
        ModelChangedError: A file is not the one `models.toml` pins.
    """
    wanted = set(paths)
    for model in load_registry().values():
        path = destination(model)
        if not wanted & {path, path.parent} or not path.is_file():
            continue
        if problem := verify(model, path):
            log.warning("models.changed", model=model.name, problem=problem)
            raise ModelChangedError(
                f"{path.name} is not the file Scout installed. "
                "Run python scripts/fetch_models.py to download it again."
            )


def missing(models: Iterable[Model] | None = None) -> list[Model]:
    """The models that are not installed, or installed wrongly."""
    wanted = list(models) if models is not None else required()
    return [model for model in wanted if verify(model, destination(model)) is not None]


def fetch(
    model: Model,
    path: Path | None = None,
    *,
    on_progress: Callable[[Progress], None] | None = None,
    index: int = 1,
    of: int = 1,
) -> Path:
    """Download one model, verify it, and put it in place.

    The bytes land in a `.part` file beside the destination and are moved only
    after the digest matches, so an interrupted download never looks like an
    installed model.

    Raises:
        DownloadError: The entry has no pinned digest, its URL is not https, the
            download failed, or what arrived does not match what was pinned.
    """
    target = path or destination(model)
    if not model.pinned:
        raise DownloadError(
            f"{model.name} has no digest in models.toml, so it is not downloaded. "
            "Pin one with scripts/fetch_models.py --pin and commit it."
        )
    if not model.url.startswith("https://"):
        raise DownloadError(f"{model.name}: only https URLs are fetched")

    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix + ".part")
    request = urllib.request.Request(  # noqa: S310 - https, checked above
        model.url, headers={"User-Agent": "scout-model-fetch"}
    )

    done = 0
    try:
        with (
            _opened(request) as response,
            partial.open("wb") as handle,
        ):
            if on_progress is not None:
                on_progress(Progress(model.name, 0, model.expected_bytes, index, of))
            while chunk := response.read(CHUNK):
                handle.write(chunk)
                done += len(chunk)
                if model.expected_bytes and done > model.expected_bytes:
                    # Already the wrong file, however much more there is of it.
                    break
                if on_progress is not None:
                    on_progress(Progress(model.name, done, model.expected_bytes, index, of))
    except OSError as error:
        partial.unlink(missing_ok=True)
        raise DownloadError(f"{model.name} could not be downloaded: {error}") from error

    found = digest_of(partial)
    size = partial.stat().st_size
    if found != model.sha256 or (model.expected_bytes and size != model.expected_bytes):
        partial.unlink(missing_ok=True)
        log.warning("models.mismatch", model=model.name, bytes=size, digest=found)
        raise DownloadError(
            f"{model.name}: what arrived does not match models.toml "
            f"({size} bytes, sha256 {found}). Deleted."
        )

    partial.replace(target)
    log.info("models.installed", model=model.name, bytes=size)
    return target


def _opened(request: urllib.request.Request) -> Any:  # noqa: ANN401 - what urlopen returns
    """Fetch, with the certificate checked by Windows as a browser's is.

    Python's own reading of the Windows store refuses a good site while the store
    still holds an expired certificate, which is how a first run fails. What
    arrived is checked against `models.toml` as before.
    """
    context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    return urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS, context=context)  # noqa: S310


def probe(model: Model, scratch: Path) -> tuple[str, int]:
    """Download a file, say what it is, and keep nothing.

    For `scripts/fetch_models.py --pin`, which exists so that a person can see
    a file's digest before committing it. It deliberately skips the digest
    check -- there is nothing to check against yet -- and just as deliberately
    never installs what it fetched: the command for inspecting an unverified
    model must not be a way of installing one.

    Returns:
        The digest and size of what arrived.

    Raises:
        DownloadError: The URL is not https, or the download failed.
    """
    if not model.url.startswith("https://"):
        raise DownloadError(f"{model.name}: only https URLs are fetched")

    scratch.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(  # noqa: S310 - https, checked above
        model.url, headers={"User-Agent": "scout-model-fetch"}
    )
    try:
        with (
            _opened(request) as response,
            scratch.open("wb") as handle,
        ):
            while chunk := response.read(CHUNK):
                handle.write(chunk)
        found = digest_of(scratch)
        size = scratch.stat().st_size
    except OSError as error:
        raise DownloadError(f"{model.name} could not be downloaded: {error}") from error
    finally:
        scratch.unlink(missing_ok=True)
    return found, size
