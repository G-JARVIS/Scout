"""What the release's smoke check calls a failure (T2.55).

Running a build belongs to the release workflow. What is checked here is that
the verdict is right, because a check that passes a broken build is worse than
no check: it is a reason to stop looking.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from smoke_core import main, problems, shipped_plugins


def a_row(plugin_id: str, *, source: str = "builtin", state: str = "loaded") -> dict[str, object]:
    return {"plugin_id": plugin_id, "source": source, "state": state, "problem": None}


def test_every_plugin_loaded_from_the_build_is_a_pass() -> None:
    assert problems([a_row("apps"), a_row("web")], {"apps", "web"}) == []


def test_a_core_that_found_no_plugins_fails() -> None:
    assert problems([], {"apps", "web"}) == ["apps was not found", "web was not found"]


def test_a_plugin_that_did_not_load_fails() -> None:
    assert problems([a_row("apps", state="error")], {"apps"}) == ["apps is error: no reason given"]


def test_a_plugin_from_anywhere_else_fails() -> None:
    found = problems([a_row("apps", source="local")], {"apps"})

    assert found == ["apps was loaded from outside the build"]


def test_it_expects_every_plugin_in_the_repository() -> None:
    assert shipped_plugins() >= {"apps", "dictation", "system", "web"}


def test_it_can_lend_the_build_the_installed_speech_models(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A core that starts without them can still stop once they are there (T3.39)."""
    exe = tmp_path / "scout-core.exe"
    exe.write_bytes(b"")
    lent: list[Path | None] = []

    def ask(exe: Path, *, models: Path | None = None) -> list[dict[str, object]]:
        lent.append(models)
        return []

    monkeypatch.setattr("smoke_core.ask", ask)
    main([str(exe), "--models", str(tmp_path)])

    assert lent == [tmp_path]


def test_a_missing_build_is_a_failure_and_not_a_pass(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([str(tmp_path / "scout-core.exe")]) == 1

    assert "there is no core" in capsys.readouterr().err
