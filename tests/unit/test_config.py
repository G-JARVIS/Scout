"""Tests for paths, settings and secrets (T0.11)."""

from __future__ import annotations

from pathlib import Path

import keyring
import pytest
import structlog
from keyring.backend import KeyringBackend
from keyring.errors import KeyringError, PasswordDeleteError

from scout.config import (
    ConfigError,
    SecretNotFoundError,
    Settings,
    app_paths,
    delete_secret,
    load_settings,
    read_secret,
    secret_ref_for,
    write_secret,
)
from scout.config.secrets import SERVICE_NAME, SecretStoreError


class InMemoryKeyring(KeyringBackend):
    """A keyring that keeps nothing on the machine running the tests."""

    priority = 1

    def __init__(self) -> None:
        # keyring ships no type information for its backend base class.
        super().__init__()  # type: ignore[no-untyped-call]
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self.store.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.store[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        if (service, username) not in self.store:
            raise PasswordDeleteError(username)
        del self.store[(service, username)]


class BrokenKeyring(InMemoryKeyring):
    """Stands in for Credential Manager being unreachable."""

    def get_password(self, service: str, username: str) -> str | None:
        raise KeyringError("no credential store")

    def set_password(self, service: str, username: str, password: str) -> None:
        raise KeyringError("no credential store")


@pytest.fixture
def credential_store(monkeypatch: pytest.MonkeyPatch) -> InMemoryKeyring:
    backend = InMemoryKeyring()
    monkeypatch.setattr(keyring, "get_keyring", lambda: backend)
    monkeypatch.setattr(keyring, "get_password", backend.get_password)
    monkeypatch.setattr(keyring, "set_password", backend.set_password)
    monkeypatch.setattr(keyring, "delete_password", backend.delete_password)
    return backend


# Paths


def test_paths_follow_the_data_model(tmp_path: Path) -> None:
    paths = app_paths(roaming=tmp_path / "roaming", local=tmp_path / "local")

    assert paths.config_file == tmp_path / "roaming" / "Scout" / "config.toml"
    assert paths.database == tmp_path / "local" / "Scout" / "data" / "scout.db"
    assert paths.logs_dir.name == "logs"
    assert paths.cache_dir.name == "cache"


def test_create_makes_every_directory_but_no_file(tmp_path: Path) -> None:
    paths = app_paths(roaming=tmp_path / "roaming", local=tmp_path / "local")
    paths.create()

    assert paths.data_dir.is_dir()
    assert paths.models_dir.is_dir()
    assert paths.logs_dir.is_dir()
    assert not paths.database.exists()
    assert not paths.config_file.exists()


def test_paths_come_from_the_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "roam"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "loc"))

    paths = app_paths()

    assert paths.roaming == tmp_path / "roam" / "Scout"
    assert paths.local == tmp_path / "loc" / "Scout"


# Settings


def test_a_missing_file_gives_the_defaults(tmp_path: Path) -> None:
    settings = load_settings(tmp_path / "config.toml")

    assert settings == Settings()
    assert settings.wake_word == "hey scout"
    assert settings.max_steps == 8


def test_settings_are_read_from_the_file(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text(
        'wake_word = "hey jarvis"\nlanguage = "hi"\ntheme = "dark"\n', encoding="utf-8"
    )

    settings = load_settings(config)

    assert settings.wake_word == "hey jarvis"
    assert settings.language == "hi"
    assert settings.theme == "dark"


def test_a_secret_in_the_settings_file_is_refused(tmp_path: Path) -> None:
    """`06-data-model.md` §1: no secret is ever written to config.toml."""
    config = tmp_path / "config.toml"
    config.write_text('api_key = "sk-not-here-thanks"\n', encoding="utf-8")

    with pytest.raises(ConfigError, match="Credential Manager"):
        load_settings(config)


def test_a_secret_shaped_field_is_refused(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text('provider_token = "abc"\n', encoding="utf-8")

    with pytest.raises(ConfigError):
        load_settings(config)


def test_an_unknown_setting_is_refused(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text('wake_word_old = "hey scout"\n', encoding="utf-8")

    with pytest.raises(ConfigError):
        load_settings(config)


def test_broken_toml_is_refused_rather_than_replaced_by_defaults(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text("wake_word = \n", encoding="utf-8")

    with pytest.raises(ConfigError, match="valid TOML"):
        load_settings(config)


def test_limits_cannot_be_raised_past_the_architecture(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text("max_steps = 50\n", encoding="utf-8")

    with pytest.raises(ConfigError):
        load_settings(config)


def test_settings_are_frozen() -> None:
    settings = Settings()

    with pytest.raises(Exception, match=r"frozen"):
        settings.wake_word = "nope"


# Secrets


def test_a_reference_reads_like_a_name() -> None:
    assert secret_ref_for("Provider", "Groq") == "provider/groq"
    assert secret_ref_for("database", "key") == "database/key"


def test_a_reference_needs_both_parts() -> None:
    with pytest.raises(ValueError, match="kind and a name"):
        secret_ref_for("provider", "  ")


def test_a_secret_round_trips(credential_store: InMemoryKeyring) -> None:
    ref = secret_ref_for("provider", "groq")
    write_secret(ref, "gsk_example_value")

    assert read_secret(ref) == "gsk_example_value"
    assert credential_store.store[(SERVICE_NAME, ref)] == "gsk_example_value"


def test_reading_a_missing_secret_raises(credential_store: InMemoryKeyring) -> None:
    with pytest.raises(SecretNotFoundError):
        read_secret("provider/absent")


def test_an_empty_secret_is_refused(credential_store: InMemoryKeyring) -> None:
    with pytest.raises(ValueError, match="empty secret"):
        write_secret("provider/groq", "")


def test_deleting_a_missing_secret_is_not_an_error(credential_store: InMemoryKeyring) -> None:
    delete_secret("provider/absent")


def test_a_deleted_secret_is_gone(credential_store: InMemoryKeyring) -> None:
    ref = secret_ref_for("provider", "groq")
    write_secret(ref, "value")
    delete_secret(ref)

    with pytest.raises(SecretNotFoundError):
        read_secret(ref)


def test_an_unreachable_store_is_reported_as_such(monkeypatch: pytest.MonkeyPatch) -> None:
    broken = BrokenKeyring()
    monkeypatch.setattr(keyring, "get_password", broken.get_password)
    monkeypatch.setattr(keyring, "set_password", broken.set_password)

    with pytest.raises(SecretStoreError):
        read_secret("provider/groq")
    with pytest.raises(SecretStoreError):
        write_secret("provider/groq", "value")


def test_no_secret_value_is_logged(credential_store: InMemoryKeyring) -> None:
    ref = secret_ref_for("provider", "groq")
    with structlog.testing.capture_logs() as logs:
        write_secret(ref, "gsk_super_secret_value")
        read_secret(ref)

    assert all("gsk_super_secret_value" not in repr(entry) for entry in logs)
