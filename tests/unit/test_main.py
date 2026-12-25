"""The core entry point starts, reports health and exits cleanly (T0.2)."""

from __future__ import annotations

from pathlib import Path

import pytest
import structlog

from scout import __version__
from scout.main import _plugin_folders, main, run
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


def test_both_plugin_folders_are_loaded(tmp_path: Path) -> None:
    """The shipped plugins and the user's, in that order.

    `paths.create()` makes the user's plugin folder on every start, so a loader
    that stopped at the first folder that existed loaded nothing at all on a
    real installation: an empty directory shadowed every built-in plugin and
    the rule route had no rules.
    """
    user_dir = tmp_path / "plugins"
    user_dir.mkdir()

    folders = _plugin_folders(user_dir)

    assert len(folders) == 2
    assert folders[0].name == "plugins"
    assert folders[0] != user_dir, "the shipped folder comes first"
    assert folders[1] == user_dir


def test_the_shipped_folder_holds_the_built_in_plugins(tmp_path: Path) -> None:
    """The path is computed from the package's location, so a move breaks it
    silently unless something checks what is actually there."""
    shipped = _plugin_folders(tmp_path / "absent")[0]

    assert (shipped / "system" / "plugin.toml").is_file()
    assert {folder.name for folder in shipped.iterdir() if folder.is_dir()} >= {
        "apps",
        "dictation",
        "system",
        "web",
    }


def test_a_missing_user_folder_is_not_an_error(tmp_path: Path) -> None:
    """A first run has no user plugins, which is not a reason to load none."""
    folders = _plugin_folders(tmp_path / "never-created")

    assert len(folders) == 1
    assert (folders[0] / "system" / "plugin.toml").is_file()
