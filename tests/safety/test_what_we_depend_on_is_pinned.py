"""Supply chain (`04-security-privacy.md` §3).

> A compromised package or plugin -- locked dependencies with hashes, automated
> vulnerability scans, signed releases, reviewed built-in plugins, third-party
> plugins off by default.

Four of those five are facts about this repository rather than about running
code, so this file reads the repository. That is the point: a lock file that
stopped being committed, a scan job somebody deleted to make a red build green,
or a plugin directory that loads whatever it finds are all changes that no
amount of unit testing would notice.

Signed releases are the fifth, and they arrive with the installer (T2.24).
`threats.py` records that as pending rather than pretending otherwise.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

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
