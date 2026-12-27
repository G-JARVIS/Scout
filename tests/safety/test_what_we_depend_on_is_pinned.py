"""Supply chain (`04-security-privacy.md` §3).

> A compromised package or plugin -- locked dependencies with hashes, automated
> vulnerability scans, signed releases, reviewed built-in plugins, third-party
> plugins off by default.

Four of those five are facts about this repository rather than about running
code, so this file reads the repository. That is the point: a lock file that
stopped being committed, a scan job somebody deleted to make a red build green,
or a plugin directory that loads whatever it finds are all changes that no
amount of unit testing would notice.

The fifth is that a release can be checked against what built it, which is in
`test_an_update_cannot_be_faked.py` (T2.73).
"""

from __future__ import annotations

import tomllib
import urllib.request
from pathlib import Path

import pytest

from scout import models
from scout.audio import SileroVad
from scout.audio.vad import VadError
from scout.audio.wake_word import FALLBACK_MODEL, OpenWakeWord, WakeWordError
from scout.config import app_paths
from scout.memory import FOLDER as EMBEDDER_FOLDER
from scout.memory.embed import FastEmbedder, ModelMissingError
from scout.stt import TranscriptionError
from scout.stt.whisper import FasterWhisper
from scout.tts.voice import PiperTts, SpeechError

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"


def test_the_python_dependencies_are_locked() -> None:
    lock = ROOT / "core" / "uv.lock"

    assert lock.is_file(), "core/uv.lock is committed on purpose"
    assert "[[package]]" in lock.read_text(encoding="utf-8")


def test_the_lock_file_carries_hashes() -> None:
    """ "Locked with hashes": a version without a digest still resolves to
    whatever the index serves today."""
    text = (ROOT / "core" / "uv.lock").read_text(encoding="utf-8")

    assert 'hash = "sha256:' in text


def test_the_desktop_dependencies_are_locked() -> None:
    lock = ROOT / "desktop" / "pnpm-lock.yaml"

    assert lock.is_file()
    assert "lockfileVersion" in lock.read_text(encoding="utf-8")


def test_the_rust_dependencies_are_locked() -> None:
    """`Cargo.lock` is committed for an application, and the shell is one."""
    assert (ROOT / "desktop" / "src-tauri" / "Cargo.lock").is_file()


def test_ci_installs_from_the_lock_file_rather_than_resolving() -> None:
    """`--frozen` is what makes a lock file a lock rather than a suggestion."""
    text = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")

    assert "uv sync --project core --frozen" in text
    assert "--frozen-lockfile" in text, "pnpm, the same way"


def test_something_scans_for_known_vulnerabilities() -> None:
    text = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")

    assert "pip-audit" in text
    assert "pnpm audit" in text or "pnpm --dir desktop audit" in text


def test_the_scan_is_a_gate_rather_than_a_report() -> None:
    """A job that cannot fail the build is a newsletter.

    Checked through the `ci` gate job, which is the one required check: a scan
    missing from its `needs` runs and is ignored.
    """
    text = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
    needs = text.split("  ci:", 1)[1].split("needs:", 1)[1].split("\n", 1)[0]

    assert "deps" in needs, f"the dependency scan is not a required job: {needs.strip()}"


def test_secrets_are_scanned_too() -> None:
    assert "gitleaks" in (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")


def test_every_shipped_plugin_is_in_this_repository() -> None:
    """ "Reviewed built-in plugins" means they arrive by review, not download.

    So: every folder under `plugins/` has a manifest and Python beside it, and
    nothing fetches a plugin from anywhere.
    """
    folders = [folder for folder in (ROOT / "plugins").iterdir() if folder.is_dir()]
    assert folders

    for folder in folders:
        assert (folder / "plugin.toml").is_file(), folder.name
        assert (folder / "main.py").is_file() or (folder / "tools.py").is_file(), folder.name


@pytest.mark.parametrize("word", ["pip install", "download", "urlretrieve", "git clone"])
def test_the_registry_never_fetches_a_plugin(word: str) -> None:
    source = (ROOT / "core" / "src" / "scout" / "plugins" / "registry.py").read_text(
        encoding="utf-8"
    )

    assert word not in source


def test_a_user_plugin_waits_for_approval() -> None:
    """Third-party plugins off by default, as the spec puts it.

    The registry's own docstring says a plugin in the user's folder is "pending
    until approved"; this asserts the code says so too, by looking for the
    approval gate rather than the comment.
    """
    source = (ROOT / "core" / "src" / "scout" / "plugins" / "registry.py").read_text(
        encoding="utf-8"
    )

    assert "approved=True" in source
    assert "pending" in source.casefold()


def test_the_python_version_is_pinned_rather_than_latest() -> None:
    """A floating interpreter is a supply chain too."""
    pyproject = tomllib.loads((ROOT / "core" / "pyproject.toml").read_text(encoding="utf-8"))

    assert pyproject["project"]["requires-python"].startswith(">=3.12")


SWAPPED = b"not the bytes models.toml pins"


@pytest.fixture
def swapped(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """A models folder where every file has been replaced since it was fetched."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    for model in models.load_registry().values():
        path = models.destination(model)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(SWAPPED)
    return app_paths().models_dir


def test_a_model_that_was_swapped_is_not_loaded(swapped: Path) -> None:
    """Checked at the door of every loader: these files are parsed by native
    code, and the check at download says nothing about the file today."""
    with pytest.raises(VadError, match="not the file"):
        SileroVad()
    with pytest.raises(WakeWordError, match="not the file"):
        OpenWakeWord(FALLBACK_MODEL)
    with pytest.raises(TranscriptionError, match="not the file"):
        FasterWhisper()
    with pytest.raises(SpeechError, match="not the file"):
        PiperTts().speak("hello")
    with pytest.raises(ModelMissingError, match="not the file"):
        FastEmbedder(folder=swapped / EMBEDDER_FOLDER)._loaded()


def test_a_model_the_user_brought_is_theirs(swapped: Path, tmp_path: Path) -> None:
    """`wake_word` may name a file of the user's own, which nobody can pin."""
    models.refuse_if_changed(tmp_path / "my_own_word.onnx")


def test_a_download_that_does_not_end_is_abandoned(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class Endless:
        served = 0

        def read(self, size: int = -1) -> bytes:
            Endless.served += size
            assert Endless.served < 100 * models.CHUNK, "it would have filled the disk"
            return b"x" * size

        def __enter__(self) -> Endless:
            return self

        def __exit__(self, *_: object) -> None:
            return None

    monkeypatch.setattr(urllib.request, "urlopen", lambda *_, **__: Endless())
    model = models.Model(
        name="x", file="x", url="https://x.test/x", sha256="a" * 64, expected_bytes=10
    )

    with pytest.raises(models.DownloadError):
        models.fetch(model, tmp_path / "x")
    assert list(tmp_path.iterdir()) == []


def test_an_installed_shell_starts_the_core_it_came_with() -> None:
    """The other two ways to find a core are a developer's, and a build that is
    given to a user must not have them: whatever starts is handed the token
    and any key that is pasted. `sidecar.rs` has the test of the choice."""
    source = (ROOT / "desktop" / "src-tauri" / "src" / "sidecar.rs").read_text(encoding="utf-8")

    assert "choose_core(cfg!(debug_assertions)," in source
    assert source.count('SCOUT_CORE_EXE")') == 1, "read in one place"
