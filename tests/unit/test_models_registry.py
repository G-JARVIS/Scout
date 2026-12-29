"""The model registry inside the core (T2.41).

`scripts/fetch_models.py` has had these rules since T1.2 and
`tests/unit/test_fetch_models.py` holds them to its word. What is new is that
the core itself fetches models, during onboarding, with progress to show -- so
the rules moved into `scout.models` and the script became a front for them.

These tests are about the new part: where the pinned list is found when Scout
is an installed executable rather than a checkout, what a caller watching a
download is told, and that an interrupted or wrong download leaves nothing
behind that could pass for an installed model.
"""

from __future__ import annotations

import hashlib
import sys
import urllib.request
from pathlib import Path

import pytest
import truststore

from scout import models
from scout import models as registry
from scout.models import DownloadError, Model, Progress, fetch, load_registry, missing, required

BYTES = b"a tiny model, for the sake of the test" * 4
DIGEST = hashlib.sha256(BYTES).hexdigest()


def a_model(**changes: object) -> Model:
    fields: dict[str, object] = {
        "name": "tiny",
        "file": "tiny.onnx",
        "url": "https://example.test/tiny.onnx",
        "sha256": DIGEST,
        "expected_bytes": len(BYTES),
    }
    fields.update(changes)
    return Model(**fields)  # type: ignore[arg-type]


class Response:
    """Enough of `urlopen`'s result to stream from."""

    def __init__(self, payload: bytes) -> None:
        self._payload = payload
        self._at = 0

    def read(self, size: int = -1) -> bytes:
        if size < 0:
            size = len(self._payload) - self._at
        chunk = self._payload[self._at : self._at + size]
        self._at += len(chunk)
        return chunk

    def __enter__(self) -> Response:
        return self

    def __exit__(self, *_: object) -> None:
        return None


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch) -> list[bytes]:
    """Serve `BYTES` for any URL, and record what was asked for."""
    asked: list[bytes] = []

    def urlopen(request: object, timeout: float = 0, **_options: object) -> Response:
        asked.append(BYTES)
        return Response(BYTES)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return asked


# --- Where the pinned list comes from ---------------------------------------


def test_the_committed_registry_is_found_from_a_checkout() -> None:
    found = registry.registry_file()

    assert found.name == "models.toml"
    assert found.is_file()


def test_the_bundled_registry_wins_in_a_bundle(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """In the installer the list ships beside the executable.

    A core that fell back to a path inside a developer's checkout would, on a
    user's laptop, find nothing and report every model as unpinned.
    """
    beside = tmp_path / "scout-core.exe"
    beside.write_bytes(b"")
    (tmp_path / "models.toml").write_text("", encoding="utf-8")
    monkeypatch.setattr(sys, "executable", str(beside))

    assert registry.registry_file() == tmp_path / "models.toml"


def test_the_real_registry_still_loads_through_the_core() -> None:
    entries = load_registry()

    assert "whisper_base_weights" in entries
    assert all(model.url.startswith("https://") for model in entries.values())


def test_required_leaves_out_the_test_fixtures() -> None:
    names = {model.name for model in required()}

    assert "hey_mycroft_clip" not in names, "nobody downloads a test recording to use Scout"
    assert "silero_vad" in names


# --- What a download reports ------------------------------------------------


def test_a_download_reports_progress_from_zero_to_done(tmp_path: Path, served: list[bytes]) -> None:
    seen: list[Progress] = []

    fetch(a_model(), tmp_path / "tiny.onnx", on_progress=seen.append, index=2, of=3)

    assert seen[0].done_bytes == 0, "something is shown before any bytes arrive"
    assert seen[-1].done_bytes == len(BYTES)
    assert seen[-1].fraction == 1.0
    assert (seen[-1].index, seen[-1].of) == (2, 3), "which model, of how many"


def test_progress_is_measured_against_the_pinned_size(tmp_path: Path, served: list[bytes]) -> None:
    """Not against the length the server announces.

    A server that reports a different size is serving a different file, and a
    progress bar that followed it would read 100% for the wrong download.
    """
    seen: list[Progress] = []

    fetch(a_model(expected_bytes=len(BYTES)), tmp_path / "tiny.onnx", on_progress=seen.append)

    assert {progress.total_bytes for progress in seen} == {len(BYTES)}


def test_a_fetched_model_is_put_in_place(tmp_path: Path, served: list[bytes]) -> None:
    path = fetch(a_model(), tmp_path / "tiny.onnx")

    assert path.read_bytes() == BYTES
    assert not list(tmp_path.glob("*.part")), "nothing half-finished is left behind"


# --- What is refused --------------------------------------------------------


def test_an_unpinned_entry_is_never_fetched(tmp_path: Path, served: list[bytes]) -> None:
    with pytest.raises(DownloadError, match="no digest"):
        fetch(a_model(sha256=""), tmp_path / "tiny.onnx")

    assert served == [], "the refusal happens before anything is requested"


def test_a_url_that_is_not_https_is_refused(tmp_path: Path, served: list[bytes]) -> None:
    with pytest.raises(DownloadError, match="https"):
        fetch(a_model(url="http://example.test/tiny.onnx"), tmp_path / "tiny.onnx")

    assert served == []


def test_a_file_that_does_not_match_is_deleted(tmp_path: Path, served: list[bytes]) -> None:
    with pytest.raises(DownloadError, match="does not match"):
        fetch(a_model(sha256="0" * 64), tmp_path / "tiny.onnx")

    assert not (tmp_path / "tiny.onnx").exists()
    assert not list(tmp_path.glob("*.part"))


def test_a_download_that_fails_leaves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(request: object, timeout: float = 0, **_options: object) -> Response:
        raise OSError("the network went away")

    monkeypatch.setattr(urllib.request, "urlopen", broken)

    with pytest.raises(DownloadError, match="network went away"):
        fetch(a_model(), tmp_path / "tiny.onnx")

    assert not list(tmp_path.glob("*"))


# --- What is still needed ---------------------------------------------------


def test_missing_reports_a_model_that_is_not_installed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(registry, "destination", lambda model: tmp_path / model.file)

    assert [model.name for model in missing([a_model()])] == ["tiny"]


def test_missing_says_nothing_about_a_model_that_is_there(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "tiny.onnx").write_bytes(BYTES)
    monkeypatch.setattr(registry, "destination", lambda model: tmp_path / model.file)

    assert missing([a_model()]) == []


def test_a_download_is_checked_by_the_certificates_windows_trusts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Python alone refused GitHub as expired on a laptop whose browser did not."""
    given: dict[str, object] = {}

    def opened(request: object, **options: object) -> None:
        given.update(options)

    monkeypatch.setattr(urllib.request, "urlopen", opened)

    models._opened(urllib.request.Request("https://example.org/model"))

    assert isinstance(given["context"], truststore.SSLContext)
