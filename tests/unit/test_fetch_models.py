"""Tests for the model fetcher (T1.2).

A model is code that runs on the user's machine, so the test that matters is
the refusal: nothing is downloaded without a pinned digest, and a file whose
digest does not match is deleted rather than kept. No test here touches the
network.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

from scout.memory import embed

import fetch_models  # isort: skip
from fetch_models import REGISTRY, Model, digest_of, load_registry, verify  # isort: skip

SHA256_LENGTH = 64
COMMIT_SHA_LENGTH = 40


@pytest.fixture
def registry_file(tmp_path: Path) -> Path:
    path = tmp_path / "models.toml"
    path.write_text(
        "[example]\n"
        'file = "example.onnx"\n'
        'url = "https://example.test/example.onnx"\n'
        'sha256 = ""\n'
        "bytes = 4\n",
        encoding="utf-8",
    )
    return path


def test_the_committed_registry_parses() -> None:
    models = load_registry(REGISTRY)

    assert "silero_vad" in models


def test_every_registry_url_is_https() -> None:
    """A model fetched over http is a model anyone on the network can replace."""
    for model in load_registry(REGISTRY).values():
        assert model.url.startswith("https://"), model.name


def test_every_registry_url_names_one_version_of_the_file() -> None:
    """A URL at a branch is a moving file. The digest still refuses what is behind it,
    but then a new installation cannot get its models at all (T3.7)."""
    fixed = re.compile(r"/[0-9a-f]{40}/|/v\d+\.\d+\.\d+/")
    for model in load_registry(REGISTRY).values():
        assert fixed.search(model.url), f"{model.name} is not at a commit or a release"


def test_every_registry_entry_declares_a_size() -> None:
    for model in load_registry(REGISTRY).values():
        assert model.expected_bytes > 0, model.name


def test_an_entry_without_a_digest_is_not_pinned(registry_file: Path) -> None:
    model = load_registry(registry_file)["example"]

    assert not model.pinned


def test_a_sixty_four_character_digest_is_pinned() -> None:
    model = Model(name="x", file="x", url="https://x.test/x", sha256="a" * 64, expected_bytes=1)

    assert model.pinned


def test_an_unpinned_model_is_never_downloaded(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    model = Model(
        name="example",
        file="example.onnx",
        url="https://example.test/example.onnx",
        sha256="",
        expected_bytes=4,
    )

    assert fetch_models.download(model, tmp_path / "example.onnx") == 1
    assert not (tmp_path / "example.onnx").exists()
    assert "no digest" in capsys.readouterr().err


def test_verify_reports_a_missing_file(tmp_path: Path) -> None:
    model = Model(
        name="x", file="x.onnx", url="https://x.test/x", sha256="a" * 64, expected_bytes=4
    )

    assert verify(model, tmp_path / "x.onnx") == "missing"


def test_verify_reports_the_wrong_size(tmp_path: Path) -> None:
    path = tmp_path / "x.onnx"
    path.write_bytes(b"abc")
    model = Model(
        name="x", file="x.onnx", url="https://x.test/x", sha256="a" * 64, expected_bytes=4
    )

    assert "expected 4" in str(verify(model, path))


def test_verify_reports_a_wrong_digest(tmp_path: Path) -> None:
    path = tmp_path / "x.onnx"
    path.write_bytes(b"abcd")
    model = Model(
        name="x", file="x.onnx", url="https://x.test/x", sha256="b" * 64, expected_bytes=4
    )

    assert "expected bbbb" in str(verify(model, path))


def test_verify_accepts_a_matching_file(tmp_path: Path) -> None:
    path = tmp_path / "x.onnx"
    path.write_bytes(b"abcd")
    model = Model(
        name="x",
        file="x.onnx",
        url="https://x.test/x",
        sha256=hashlib.sha256(b"abcd").hexdigest(),
        expected_bytes=4,
    )

    assert verify(model, path) is None


def test_verify_refuses_an_unpinned_entry_even_when_the_file_is_there(tmp_path: Path) -> None:
    """Present is not the same as vetted."""
    path = tmp_path / "x.onnx"
    path.write_bytes(b"abcd")
    model = Model(name="x", file="x.onnx", url="https://x.test/x", sha256="", expected_bytes=4)

    assert "no pinned digest" in str(verify(model, path))


def test_the_digest_helper_matches_hashlib(tmp_path: Path) -> None:
    path = tmp_path / "x.bin"
    path.write_bytes(b"scout" * 1000)

    assert digest_of(path) == hashlib.sha256(b"scout" * 1000).hexdigest()
    assert len(digest_of(path)) == SHA256_LENGTH


def test_check_reports_every_model_without_downloading(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(*_args: object, **_kwargs: object) -> int:
        raise AssertionError("--check must not download")

    monkeypatch.setattr(fetch_models, "download", refuse)
    monkeypatch.setattr(fetch_models, "destination", lambda model: tmp_path / model.file)

    assert fetch_models.main(["--check"]) == 1  # nothing is installed in a temp dir
    assert "missing" in capsys.readouterr().out


def test_an_unknown_model_name_is_an_error() -> None:
    with pytest.raises(SystemExit):
        fetch_models.main(["not_a_model"])


def test_optional_entries_are_not_fetched_by_default() -> None:
    """A test recording is not something a user downloads to run Scout."""
    registry = load_registry(REGISTRY)
    optional = [name for name, model in registry.items() if model.optional]

    assert optional, "the fixtures used by the wake-word test should be optional"
    for name in optional:
        assert "clip" in name or "mycroft" in name, name


def test_check_does_not_fail_on_a_missing_optional_entry(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A fixture nobody installed is not a broken setup."""
    only_optional = {
        name: model for name, model in load_registry(REGISTRY).items() if model.optional
    }
    monkeypatch.setattr(fetch_models, "load_registry", lambda *_args: only_optional)
    monkeypatch.setattr(fetch_models, "destination", lambda model: tmp_path / model.file)

    assert fetch_models.main(["--check", "--all"]) == 0
    assert "optional" in capsys.readouterr().out


# --- The memory embedder's files (T2.45) ------------------------------------


EMBEDDER_ENTRIES = (
    "embedder_weights",
    "embedder_tokenizer",
    "embedder_tokenizer_config",
    "embedder_config",
    "embedder_special_tokens",
)


def test_the_embedder_model_is_in_the_registry() -> None:
    """Until T2.45 it was not: fastembed downloaded it itself, at first use,
    from whatever Hugging Face served that day."""
    registry = load_registry()
    for name in EMBEDDER_ENTRIES:
        assert name in registry, f"{name} is missing from models.toml"


def test_every_embedder_file_is_pinned_by_digest() -> None:
    registry = load_registry()
    for name in EMBEDDER_ENTRIES:
        model = registry[name]
        assert model.pinned, f"{name} has no digest"
        assert model.expected_bytes > 0, f"{name} has no expected size"


def test_the_embedder_files_land_in_one_folder() -> None:
    """`FastEmbedder` is pointed at a folder, so the entries must agree on it."""
    registry = load_registry()
    folders = {Path(registry[name].file).parent.as_posix() for name in EMBEDDER_ENTRIES}
    assert folders == {embed.FOLDER}


def test_the_embedder_files_come_from_one_pinned_revision() -> None:
    """A URL at `main` is a moving file, and a digest against a moving file
    fails for the wrong reason a month later."""
    registry = load_registry()
    revisions = {
        registry[name].url.split("/resolve/")[1].split("/")[0] for name in EMBEDDER_ENTRIES
    }
    assert len(revisions) == 1
    assert len(revisions.pop()) == COMMIT_SHA_LENGTH


def test_the_embedder_is_not_optional() -> None:
    """Recall without it is text matching, which is a different product."""
    registry = load_registry()
    assert not any(registry[name].optional for name in EMBEDDER_ENTRIES)
