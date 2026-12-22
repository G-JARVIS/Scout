"""Tests for the wake-word setting (T1.4).

Three things are checked here: that the grammar accepts exactly the three forms
the settings screen can produce, that a settings file carrying something else is
refused with a message a user can act on, and that each choice resolves to the
right model — or to no detector at all, which is the one case that must load
nothing.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scout.audio import detector_for, policy_for, resolve_model
from scout.audio import wake_word as wake_word_module
from scout.audio.wake_word import BUNDLED_MODEL, WakeWordError
from scout.config import ConfigError, Settings, load_settings
from scout.config.settings import WakeWordChoice, WakeWordKind

CUSTOM = "custom:hey_scout_v1.onnx"


@pytest.fixture
def models(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A models folder of our own, so a test never depends on what is installed."""
    monkeypatch.setattr(wake_word_module, "model_dir", lambda: tmp_path)
    return tmp_path


# The grammar


def test_off_parses() -> None:
    choice = WakeWordChoice.parse("off")

    assert choice.kind is WakeWordKind.OFF
    assert not choice.enabled
    assert choice.file is None


def test_bundled_parses() -> None:
    choice = WakeWordChoice.parse("bundled")

    assert choice.kind is WakeWordKind.BUNDLED
    assert choice.enabled


def test_a_custom_model_parses() -> None:
    choice = WakeWordChoice.parse(CUSTOM)

    assert choice.kind is WakeWordKind.CUSTOM
    assert choice.file == "hey_scout_v1.onnx"
    assert choice.enabled


def test_case_and_space_do_not_change_the_meaning() -> None:
    assert WakeWordChoice.parse("  OFF  ") == WakeWordChoice.parse("off")
    assert WakeWordChoice.parse(" Custom:Hey_Scout_V1.ONNX ") == WakeWordChoice.parse(CUSTOM)


def test_a_choice_round_trips_through_its_text() -> None:
    """What is written back to the file must parse to the same thing."""
    for value in ("off", "bundled", CUSTOM):
        assert str(WakeWordChoice.parse(value)) == value


def test_a_phrase_is_refused_with_the_three_forms_in_the_message() -> None:
    """The design spec talks about wake words as phrases, so this is the
    mistake a user will actually make."""
    with pytest.raises(ValueError, match=r"off.*bundled.*custom") as error:
        WakeWordChoice.parse("hey scout")

    assert "hey scout" in str(error.value)


@pytest.mark.parametrize(
    "value",
    ["", "   ", "on", "custom", "custom:", "custom:model.bin", "bundled.onnx", "hey_jarvis"],
)
def test_nonsense_is_refused(value: str) -> None:
    with pytest.raises(ValueError, match=r"wake.word|file name|onnx"):
        WakeWordChoice.parse(value)


@pytest.mark.parametrize(
    "value",
    [
        "custom:../evil.onnx",
        "custom:..\\evil.onnx",
        "custom:sub/model.onnx",
        "custom:sub\\model.onnx",
        "custom:C:/windows/x.onnx",
    ],
)
def test_a_path_is_refused_so_only_the_models_folder_is_read(value: str) -> None:
    """A model is code. A custom one is the user's choice, but it is chosen from
    their models folder, not from anywhere a settings file can point at."""
    with pytest.raises(ValueError, match="models folder"):
        WakeWordChoice.parse(value)


def test_a_custom_choice_without_a_file_is_impossible() -> None:
    with pytest.raises(ValueError, match="needs a file"):
        WakeWordChoice(WakeWordKind.CUSTOM)


def test_a_bundled_choice_with_a_file_is_impossible() -> None:
    with pytest.raises(ValueError, match="only a custom one"):
        WakeWordChoice(WakeWordKind.BUNDLED, "hey_scout_v1.onnx")


# The setting


def test_the_default_is_the_bundled_phrase() -> None:
    """The spec's default is a custom "Hey Scout" that is not trained yet
    (T1.33), so the honest default is what Scout actually ships."""
    assert Settings().wake_word == "bundled"
    assert Settings().wake_word_choice.kind is WakeWordKind.BUNDLED


def test_the_setting_is_stored_in_its_canonical_form() -> None:
    assert Settings(wake_word=" CUSTOM:Hey_Scout_V1.ONNX ").wake_word == CUSTOM


def test_a_bad_setting_is_refused_when_the_file_is_read(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text('wake_word = "hey scout"\n', encoding="utf-8")

    with pytest.raises(ConfigError, match="invalid setting"):
        load_settings(config)


def test_a_good_setting_survives_the_file(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text(f'wake_word = "{CUSTOM}"\nwake_word_on_battery = true\n', encoding="utf-8")

    settings = load_settings(config)

    assert settings.wake_word_choice.file == "hey_scout_v1.onnx"
    assert settings.wake_word_on_battery


# Resolving to a model


def test_off_resolves_to_no_model(models: Path) -> None:
    assert resolve_model(WakeWordChoice.parse("off")) is None


def test_bundled_resolves_to_the_bundled_model(models: Path) -> None:
    assert resolve_model(WakeWordChoice.parse("bundled")) == models / BUNDLED_MODEL


def test_a_custom_model_resolves_inside_the_models_folder(models: Path) -> None:
    (models / "hey_scout_v1.onnx").write_bytes(b"not really a model")

    resolved = resolve_model(WakeWordChoice.parse(CUSTOM))

    assert resolved == models / "hey_scout_v1.onnx"
    assert resolved.parent == models


def test_a_missing_custom_model_names_the_folder_and_the_setting(models: Path) -> None:
    """The usual cause is a model trained elsewhere and never copied over."""
    with pytest.raises(WakeWordError) as error:
        resolve_model(WakeWordChoice.parse(CUSTOM))

    message = str(error.value)
    assert "hey_scout_v1.onnx" in message
    assert str(models) in message
    assert "config.toml" in message


# Building the detector


def test_off_builds_no_detector_at_all(models: Path) -> None:
    """AC6: with the wake word off, nothing is loaded and no audio is read.

    A detector that exists is a detector that could be armed by mistake, so off
    returns None rather than something that always answers no.
    """
    assert detector_for(Settings(wake_word="off")) is None


def test_a_wake_word_without_its_feature_models_says_how_to_fix_it(models: Path) -> None:
    """The phrase model is useless without the two models every phrase shares.

    This is the state a fresh clone is in, so the message has to name the
    fetcher rather than the missing file alone. A corrupt phrase model, which
    needs the feature models present to get that far, is covered in
    `tests/integration/test_wake_word_model.py`.
    """
    (models / "hey_scout_v1.onnx").write_bytes(b"not really a model")

    with pytest.raises(WakeWordError, match="fetch_models"):
        detector_for(Settings(wake_word=CUSTOM))


# The policy the gate reads


def test_the_policy_follows_the_setting() -> None:
    assert policy_for(Settings(wake_word="bundled")).enabled
    assert not policy_for(Settings(wake_word="off")).enabled


def test_the_battery_choice_reaches_the_policy() -> None:
    assert not policy_for(Settings()).on_battery
    assert policy_for(Settings(wake_word_on_battery=True)).on_battery
