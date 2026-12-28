"""Where Scout keeps things on disk (T0.11).

Straight from `06-data-model.md` §1. Roaming settings in ``%APPDATA%``, because
they are small and follow the user; everything heavy in ``%LOCALAPPDATA%``,
because a 2 GB model has no business on a roaming profile.

Every path is derived from environment variables rather than hard-coded, so a
test can point the whole tree at a temporary directory and nothing escapes it.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

__all__ = ["APP_NAME", "AppPaths", "app_paths"]

APP_NAME = "Scout"


@dataclass(frozen=True, slots=True)
class AppPaths:
    """Every directory and file Scout owns."""

    roaming: Path
    local: Path

    @property
    def config_file(self) -> Path:
        return self.roaming / "config.toml"

    @property
    def data_dir(self) -> Path:
        return self.local / "data"

    @property
    def database(self) -> Path:
        return self.data_dir / "scout.db"

    @property
    def models_dir(self) -> Path:
        return self.local / "models"

    @property
    def plugins_dir(self) -> Path:
        return self.local / "plugins"

    @property
    def logs_dir(self) -> Path:
        return self.local / "logs"

    @property
    def cache_dir(self) -> Path:
        """Temporary screenshots. Emptied after each request and on start."""
        return self.local / "cache"

    @property
    def browser_dir(self) -> Path:
        """The profile of Scout's own browser window: its cookies (F20 §7)."""
        return self.data_dir / "browser"

    def create(self) -> None:
        """Make every directory. Files are created by whoever owns them."""
        for directory in (
            self.roaming,
            self.data_dir,
            self.models_dir,
            self.plugins_dir,
            self.logs_dir,
            self.cache_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)


def _base(variable: str, fallback: Path) -> Path:
    value = os.environ.get(variable)
    return Path(value) if value else fallback


def app_paths(*, roaming: Path | None = None, local: Path | None = None) -> AppPaths:
    """Resolve Scout's paths.

    Args:
        roaming: Overrides ``%APPDATA%``. For tests.
        local: Overrides ``%LOCALAPPDATA%``. For tests.
    """
    home = Path.home()
    roaming_base = roaming or _base("APPDATA", home / ".config")
    local_base = local or _base("LOCALAPPDATA", home / ".local" / "share")
    return AppPaths(roaming=roaming_base / APP_NAME, local=local_base / APP_NAME)
