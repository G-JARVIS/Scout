"""Configuration: non-secret settings from a file, secrets from the keyring.

The split is the point. `06-data-model.md` §1 puts settings in
``%APPDATA%\\Scout\\config.toml`` and says no secret is ever written there or to
the database; a secret lives in Windows Credential Manager and the database
holds only the *name* of its entry. This package is the one place that knows
which is which.
"""

from __future__ import annotations

from scout.config.paths import AppPaths, app_paths
from scout.config.secrets import (
    SecretNotFoundError,
    SecretStoreError,
    delete_secret,
    read_secret,
    secret_exists,
    secret_ref_for,
    write_secret,
)
from scout.config.settings import (
    ConfigError,
    Settings,
    load_settings,
    save_settings,
    with_setting,
)

__all__ = [
    "AppPaths",
    "ConfigError",
    "SecretNotFoundError",
    "SecretStoreError",
    "Settings",
    "app_paths",
    "delete_secret",
    "load_settings",
    "read_secret",
    "save_settings",
    "secret_exists",
    "secret_ref_for",
    "with_setting",
    "write_secret",
]
