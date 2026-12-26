"""The core entry point starts, reports health and exits cleanly (T0.2)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import structlog

from scout import __version__
from scout.config import app_paths
from scout.main import _shell, _shipped_plugins, main, run
from scout.store import open_store
from scout.store.records import record_action, record_command, start_session


@pytest.fixture(autouse=True)
def _temporary_profile(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """main() creates Scout's directories; keep them out of the real profile."""
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))


async def test_main_exits_cleanly() -> None:
    """--health is how an installation is checked; without it the core listens
    for a shell and does not return until it is stopped."""
    assert await main(["--health"]) == 0


def test_run_exits_cleanly() -> None:
    assert run(["--health"]) == 0


async def test_health_line_is_logged_once() -> None:
    with structlog.testing.capture_logs() as entries:
        await main(["--health"])

    health_lines = [entry for entry in entries if entry["event"] == "core.health"]
    assert len(health_lines) == 1
    health = health_lines[0]
    assert health["status"] == "ok"
    assert health["version"] == __version__


async def test_health_line_carries_no_secret_keys() -> None:
    """INFO must never carry secrets; see docs/specs/04-security-privacy.md."""
    forbidden = {"token", "api_key", "key", "secret", "transcript", "password"}

    with structlog.testing.capture_logs() as entries:
        await main(["--health"])

    for entry in entries:
        assert forbidden.isdisjoint(entry.keys()), entry["event"]


# --verify-audit (T2.1)


async def test_verify_audit_reports_an_intact_log(
    capsys: pytest.CaptureFixture[str], credential_store: object
) -> None:
    assert await main(["--verify-audit"]) == 0

    assert "intact" in capsys.readouterr().out


async def test_verify_audit_reports_an_altered_log(
    capsys: pytest.CaptureFixture[str], credential_store: object
) -> None:
    """A row edited behind the core's back has to be reported, and has to make
    the command fail -- a script that runs this reads the exit status."""
    with open_store() as connection:
        session_id = start_session(connection, channel="voice")
        command_id = record_command(
            connection, session_id=session_id, transcript="volume 30", route="rule", status="ok"
        )
        record_action(
            connection,
            command_id=command_id,
            plugin_id="system",
            tool="set_volume",
            arguments={"percent": 30},
            params={"percent": {"type": "integer"}},
            risk_tier=1,
            confirmation="voice",
            status="ok",
        )
        connection.execute("UPDATE actions SET args_json = '{\"percent\":100}'")

    assert await main(["--verify-audit"]) == 1

    output = capsys.readouterr().out
    assert "ALTERED" in output
    assert "row_hash does not match" in output


# Which plugins a started core loads (T2.34)


def test_the_shipped_folder_holds_the_built_in_plugins() -> None:
    """The path is computed from the package's location, so a move breaks it
    silently unless something checks what is actually there.

    `paths.create()` makes the user's plugin folder on every start, so a loader
    that stopped at the first folder that existed loaded nothing at all on a
    real installation: an empty directory shadowed every built-in plugin and
    the rule route had no rules. Both roots now go to the registry, which reads
    the shipped one first (T2.34, T2.6).
    """
    shipped = _shipped_plugins()

    assert (shipped / "system" / "plugin.toml").is_file()
    assert {folder.name for folder in shipped.iterdir() if folder.is_dir()} >= {
        "apps",
        "dictation",
        "system",
        "web",
    }


# The installed layout (T2.55)


@pytest.fixture
def installed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """A core that believes it was installed, laid out as the installer does it.

    `%LOCALAPPDATA%\\Scout` holds the shell, `core\\` holds PyInstaller's folder,
    and the user's own data sits beside both. Nothing here is a real build;
    `scripts/smoke_core.py` runs one of those.
    """
    install = app_paths().local
    bundle = install / "core" / "_internal"
    (bundle / "scout").mkdir(parents=True)
    (bundle / "plugins" / "system").mkdir(parents=True)
    (install / "scout-desktop.exe").touch()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    monkeypatch.setattr(sys, "executable", str(install / "core" / "scout-core.exe"))
    monkeypatch.setattr("scout.main.__file__", str(bundle / "scout" / "main.py"))
    return install


def test_an_installed_core_reads_its_plugins_from_the_bundle(installed: Path) -> None:
    """The built-ins are the ones inside the build, wherever that was put."""
    assert _shipped_plugins() == installed / "core" / "_internal" / "plugins"


def test_the_shipped_folder_is_never_the_user_s(installed: Path) -> None:
    """The shipped folder is approved at install and the user's is not, so the
    two being one folder would approve whatever is in it (F10 section 12)."""
    assert _shipped_plugins().resolve() != app_paths().plugins_dir.resolve()


def test_signing_in_starts_the_shell_and_not_the_core(installed: Path) -> None:
    """The shell owns the token and starts the core, so a core started on its
    own by Windows has nobody to serve and exits."""
    assert _shell() == installed / "scout-desktop.exe"


def test_a_build_with_no_shell_beside_it_has_nothing_to_start(installed: Path) -> None:
    (installed / "scout-desktop.exe").unlink()

    assert _shell() is None


def test_a_checkout_has_nothing_to_start_at_login() -> None:
    assert _shell() is None


async def test_turning_it_on_in_a_checkout_says_why_not(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Said, and not saved: a setting that is on with nothing behind it is the
    state this command exists to avoid."""
    assert await main(["autostart", "on"]) == 1

    assert "installed" in capsys.readouterr().out
    assert not app_paths().config_file.exists()
