"""The non-secret settings file (T0.11).

`06-data-model.md` §1: ``config.toml`` holds hotkeys, language and theme — and
no secret, ever. That last part is enforced here rather than written down and
hoped for: a file carrying a key-shaped field is rejected, with a message
pointing at the keyring, because a secret in a plain file on disk is a finding
whether or not anyone has read it yet.

Unknown keys are rejected too. A setting that was renamed and is still in
someone's file should say so, not silently do nothing.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from scout.log import SECRET_KEYS

__all__ = ["ConfigError", "Settings", "load_settings"]


class ConfigError(Exception):
    """The settings file cannot be used as written."""


class Settings(BaseModel):
    """Everything the user can change that is not a secret.

    Defaults are the ones in the design spec; anything the spec leaves open is
    marked in the field description rather than guessed at silently.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    # Voice and language
    wake_word: str = "hey scout"
    # The design spec's risk table: "wake word only when plugged in, unless the
    # user turns it on". An always-listening detector costs battery, so the
    # default protects a laptop that is not plugged in. T1.4 adds the rest of
    # the wake-word choice (bundled, custom, or off).
    wake_word_on_battery: bool = False
    language: Literal["en", "hi", "auto"] = "auto"
    hotkey: str = "ctrl+alt+space"

    # Interface
    theme: Literal["system", "light", "dark"] = "system"
    start_minimised: bool = True

    # Limits from `02-architecture.md` §4. They are settings rather than
    # constants because the reference laptop is not everyone's laptop, but the
    # ceilings stay: the Guard and the agent loop read them, so a user cannot
    # set them to "no limit".
    max_steps: Annotated[int, Field(ge=1, le=8)] = 8
    request_timeout_s: Annotated[float, Field(gt=0, le=60)] = 60.0
    plugin_timeout_s: Annotated[float, Field(gt=0, le=10)] = 10.0
    silence_ms: Annotated[int, Field(ge=200, le=3000)] = 800
    capture_seconds: Annotated[int, Field(ge=1, le=30)] = 30

    # Confirmation. How long a T2 voice "yes" stays on offer before the action
    # lapses; the design spec does not fix it, so this is a guess marked as one.
    confirm_timeout_s: Annotated[float, Field(gt=0, le=120)] = 15.0


def _reject_secrets(raw: dict[str, object], source: Path) -> None:
    offenders = sorted(
        key
        for key in raw
        if key.lower() in SECRET_KEYS
        or any(key.lower().endswith(f"_{name}") for name in SECRET_KEYS)
    )
    if offenders:
        raise ConfigError(
            f"{source} contains {len(offenders)} secret-shaped field(s). "
            "Secrets belong in Windows Credential Manager, read through "
            "scout.config.read_secret, never in a settings file."
        )


def load_settings(config_file: Path) -> Settings:
    """Read ``config.toml``, or return the defaults if it is not there yet.

    A missing file is normal on a first run. A malformed one is not, and is
    raised rather than quietly replaced with defaults: starting with settings
    the user did not choose is worse than refusing to start.
    """
    if not config_file.is_file():
        return Settings()

    try:
        raw = tomllib.loads(config_file.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{config_file} is not valid TOML: {exc}") from exc

    _reject_secrets(raw, config_file)

    try:
        return Settings.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(
            f"{config_file} has {exc.error_count()} invalid setting(s): {exc}"
        ) from exc
