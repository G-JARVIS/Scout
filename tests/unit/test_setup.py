"""First-run setup: what is missing, and where each answer goes (T2.41).

`07-quality.md` §12's seven steps, from the core's side. The tests worth having
here are about the two things a wizard gets wrong: asking again for something
the user already did, and recording an answer somewhere it cannot be read back.

So most of this file is `status()` -- which asks the three stores rather than a
"has seen the wizard" flag -- and `apply_setting()`, which routes each key to
the one place it belongs and refuses the keys that belong nowhere.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from scout.brain import use_ollama
from scout.config import ConfigError, Settings, secret_ref_for, write_secret
from scout.setup import COMPLETED_KEY, Model, apply_setting, complete, status
from scout.store import Connection, Store, apply_migrations, open_database

KEY = "3" * 64
GEMINI = secret_ref_for("provider", "gemini")


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Iterator[Connection]:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    yield opened
    opened.close()


@pytest.fixture
def config_file(tmp_path: Path) -> Path:
    return tmp_path / "config.toml"


def installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, present: bool) -> list[Model]:
    """One pinned model, present on disk or not."""
    model = Model(
        name="tiny",
        file="tiny.onnx",
        url="https://example.test/tiny.onnx",
        sha256="b" * 64,
        expected_bytes=0,
    )
    path = tmp_path / "models" / model.file
    path.parent.mkdir(parents=True, exist_ok=True)
    if present:
        path.write_bytes(b"")
        monkeypatch.setattr("scout.models.digest_of", lambda _: model.sha256)
    monkeypatch.setattr("scout.models.destination", lambda m: tmp_path / "models" / m.file)
    return [model]


# --- What setup still needs -------------------------------------------------


def test_a_fresh_install_needs_a_name_a_provider_and_models(
    connection: Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first run, as a new user has it: nothing chosen, nothing downloaded."""
    state = status(connection, Settings(), models=installed(tmp_path, monkeypatch, present=False))

    assert state.needs_name
    assert state.needs_provider
    assert state.needs_models
    assert not state.done
    assert state.remaining == ("name", "provider", "models", "privacy", "demo")


def test_a_name_that_was_entered_is_not_asked_for_again(
    connection: Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    apply_setting(connection, Settings(), "profile.display_name", "Gandharva")

    state = status(connection, Settings(), models=installed(tmp_path, monkeypatch, present=False))

    assert not state.needs_name
    assert state.display_name == "Gandharva"
    assert "name" not in state.remaining


def test_a_stored_key_answers_the_provider_step(
    connection: Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Step 4 is "paste a key **or** pick offline mode", so a key finishes it."""
    write_secret(GEMINI, "AIza-not-a-real-key")

    state = status(connection, Settings(), models=installed(tmp_path, monkeypatch, present=False))

    assert state.has_key
    assert not state.needs_provider


def test_going_offline_answers_it_without_a_key(
    connection: Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A local model needs no key, and asking for one would be asking for a key
    the user has already said they do not want."""
    offline = Settings(offline=True)

    state = status(connection, offline, models=installed(tmp_path, monkeypatch, present=False))

    assert state.offline
    assert not state.needs_provider


def test_naming_ollama_answers_it_only_once_there_is_a_model(
    connection: Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The setup of v0.2 took the name for an answer, and left a user with no model."""
    named = Settings(provider="ollama")
    models = installed(tmp_path, monkeypatch, present=False)
    assert status(connection, named, models=models).needs_provider

    use_ollama(connection, "qwen3:4b")

    state = status(connection, named, models=models)
    assert not state.needs_provider
    assert not state.offline, "it may be another computer, and speech may go to a cloud"


def test_a_key_for_another_provider_does_not_answer_a_chosen_one(
    connection: Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Once a provider is named, that is the one whose key matters.

    A user who pasted a Gemini key and then chose Groq has not finished step 4,
    and a wizard that said otherwise would leave them at a Scout that cannot
    answer anything.
    """
    write_secret(GEMINI, "AIza-not-a-real-key")

    absent = installed(tmp_path, monkeypatch, present=False)
    state = status(connection, Settings(provider="groq"), models=absent)

    assert not state.has_key
    assert state.needs_provider


def test_installed_models_answer_the_download_step(
    connection: Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = status(connection, Settings(), models=installed(tmp_path, monkeypatch, present=True))

    assert not state.needs_models
    assert state.models_missing == ()


def test_setup_is_done_when_nothing_is_missing(
    connection: Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    apply_setting(connection, Settings(), "profile.display_name", "Gandharva")
    write_secret(GEMINI, "AIza-not-a-real-key")

    state = status(connection, Settings(), models=installed(tmp_path, monkeypatch, present=True))

    assert state.done
    assert state.remaining == ("privacy", "demo"), "the two steps nothing can detect afterwards"


def test_a_finished_setup_leaves_no_steps(
    connection: Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    apply_setting(connection, Settings(), "profile.display_name", "Gandharva")
    write_secret(GEMINI, "AIza-not-a-real-key")
    complete(connection)

    state = status(connection, Settings(), models=installed(tmp_path, monkeypatch, present=True))

    assert state.remaining == ()
    assert state.completed_version is not None


def test_removing_the_key_puts_the_step_back(
    connection: Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`done` is about now, not about having once finished.

    A user who removed their key has an app that cannot answer, and the wizard
    is the only screen that can tell them why.
    """
    apply_setting(connection, Settings(), "profile.display_name", "Gandharva")
    complete(connection)

    state = status(connection, Settings(), models=installed(tmp_path, monkeypatch, present=True))

    assert not state.done
    assert state.remaining == ("provider",)


# --- Where an answer goes ---------------------------------------------------


def test_the_hotkey_goes_to_the_settings_file(connection: Connection, config_file: Path) -> None:
    updated, stored = apply_setting(
        connection, Settings(), "hotkey", "ctrl+shift+space", config_file=config_file
    )

    assert updated.hotkey == "ctrl+shift+space"
    assert stored == "ctrl+shift+space"
    assert "ctrl+shift+space" in config_file.read_text(encoding="utf-8")


def test_the_name_goes_to_the_profile_row(connection: Connection, config_file: Path) -> None:
    apply_setting(connection, Settings(), "profile.display_name", "  Gandharva  ")

    profile = Store(connection).profile.current()
    assert profile is not None
    assert profile.display_name == "Gandharva", "trimmed, because a name is not whitespace"
    assert not config_file.exists(), "who the user is does not belong in config.toml"


def test_the_language_the_transcriber_uses_goes_to_the_profile(connection: Connection) -> None:
    apply_setting(connection, Settings(), "profile.language", "hinglish")

    profile = Store(connection).profile.current()
    assert profile is not None
    assert profile.language == "hinglish"


def test_a_retention_window_goes_to_the_settings_table(connection: Connection) -> None:
    apply_setting(connection, Settings(), "retention.actions_days", 365)

    assert Store(connection).settings.value("retention.actions_days") == 365


def test_an_invalid_value_is_refused_rather_than_coerced(
    connection: Connection, config_file: Path
) -> None:
    """A settings screen that stores something else than what was asked for
    is a settings screen that lies."""
    with pytest.raises(ConfigError):
        apply_setting(connection, Settings(), "max_steps", 400, config_file=config_file)

    assert not config_file.exists()


def test_an_empty_name_is_refused(connection: Connection) -> None:
    with pytest.raises(ConfigError, match="cannot be empty"):
        apply_setting(connection, Settings(), "profile.display_name", "   ")


def test_a_key_the_shell_may_not_set_is_refused(connection: Connection) -> None:
    """The allow-list, as a negative. `settings.set` arrives over IPC, so the
    set of keys it can reach is a security boundary, not a convenience."""
    for key in ("provider_api_key", "database.key", "anything.else", "../config.toml"):
        with pytest.raises(ConfigError, match="not a setting"):
            apply_setting(connection, Settings(), key, "x")


def test_completing_setup_records_the_version_that_did_it(connection: Connection) -> None:
    record = complete(connection)

    stored = Store(connection).settings.value(COMPLETED_KEY)
    assert isinstance(stored, dict)
    assert stored["version"] == record["version"]
    assert stored["at"].endswith("+00:00")
