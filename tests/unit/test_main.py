"""The core entry point starts, reports health and exits cleanly (T0.2)."""

from __future__ import annotations

from pathlib import Path

import pytest
import structlog

from scout import __version__
from scout.main import main, run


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
