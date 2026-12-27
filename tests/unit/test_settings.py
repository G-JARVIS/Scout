"""Writing `config.toml` back out (T2.40).

Reading it is `tests/unit/test_config.py`'s subject. Writing is new: the
autostart command and the settings screen both change a setting and have to
leave a file the next start can read.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from scout.config import ConfigError, Settings, load_settings, save_settings, with_setting


def test_only_what_the_user_chose_is_written(tmp_path: Path) -> None:
    """A dump of every field would freeze today's defaults into the file."""
    config_file = tmp_path / "config.toml"

    save_settings(config_file, with_setting(Settings(), start_at_login=True))

    written = tomllib.loads(config_file.read_text(encoding="utf-8"))
    assert written == {"start_at_login": True}


def test_what_was_written_reads_back_the_same(tmp_path: Path) -> None:
    config_file = tmp_path / "config.toml"
    settings = with_setting(Settings(), briefing="silent", start_at_login=True, theme="dark")

    save_settings(config_file, settings)

    assert load_settings(config_file) == settings


def test_an_invalid_setting_never_reaches_the_file(tmp_path: Path) -> None:
    """`model_copy(update=...)` would have written "sometimes" happily."""
    with pytest.raises(ConfigError, match="not a valid setting"):
        with_setting(Settings(), briefing="sometimes")


def test_the_briefing_is_on_and_spoken_by_default() -> None:
    """F16 §12: a P1 feature that is off by default is not shipped."""
    assert Settings().briefing == "on"


def test_starting_at_login_is_off_until_the_user_asks(tmp_path: Path) -> None:
    """Nothing registers itself with Windows on a first run."""
    assert Settings().start_at_login is False


def test_the_folders_for_files_survive_the_file(tmp_path: Path) -> None:
    """None is the usual three and an empty list is none at all (F19)."""
    config_file = tmp_path / "config.toml"

    for chosen in ((r"C:\Work", r"D:\College\Sem 5"), (), None):
        settings = with_setting(Settings(), file_folders=chosen)
        save_settings(config_file, settings)
        assert load_settings(config_file).file_folders == chosen


@pytest.mark.parametrize("folder", ["Documents", r"..\Work", r"\\server\share", r"\Work", "C:Work"])
def test_a_folder_for_files_is_a_full_local_path(folder: str) -> None:
    with pytest.raises(ConfigError, match="full path on this computer"):
        with_setting(Settings(), file_folders=(folder,))
