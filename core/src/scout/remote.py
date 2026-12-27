"""What Scout has been told since it was built (`07-quality.md` §9, T3.19).

One small file on the website can switch off a feature that shipped, or a plugin
that turned out to be broken. The shell fetches it, checks its signature, and gives
the core the text: in the environment when it starts the core, so that a blocked
plugin never loads, and in a frame when the file changes.

What it can say is what `RemoteConfig` has fields for. It cannot name a setting, a
tier, a permission or an address, and nothing in it is run. It can only take away:
what the user turned off stays off, whatever this says.
"""

from __future__ import annotations

import os
from typing import Annotated, Final

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from scout.log import get_logger

__all__ = [
    "DEFAULTS",
    "ENVIRONMENT",
    "FLAGS",
    "MOST_CHARACTERS",
    "RemoteConfig",
    "from_environment",
    "read",
]

log = get_logger(__name__)

ENVIRONMENT: Final = "SCOUT_REMOTE_CONFIG"
"""Where the shell leaves the text for a core it is starting."""

FLAGS: Final = frozenset({"suggestions"})
"""The features that can be switched off from outside. A name that is not here
does nothing: the file is written for every version of Scout at once."""

MOST_CHARACTERS: Final = 16_000

Version = Annotated[str, Field(pattern=r"^\d+\.\d+\.\d+$")]


class BlockedPlugin(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore", strict=True)

    id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
    versions: Annotated[list[Version], Field(min_length=1, max_length=50)] | None = None
    """Which versions of it, or None for all of them."""


class RemoteConfig(BaseModel):
    """The whole of what the file may say."""

    model_config = ConfigDict(frozen=True, extra="ignore", strict=True)

    serial: Annotated[int, Field(ge=0)]
    """Goes up each time the file is signed. The shell refuses one that went down."""
    flags: dict[str, bool] = Field(default_factory=dict)
    minimum_version: Version | None = None
    """The shell's to act on: it is the shell that updates."""
    disabled_plugins: Annotated[list[BlockedPlugin], Field(max_length=50)] = Field(
        default_factory=list
    )

    @field_validator("flags")
    @classmethod
    def _known(cls, value: dict[str, bool]) -> dict[str, bool]:
        return {name: on for name, on in value.items() if name in FLAGS}

    def allows(self, flag: str) -> bool:
        """Whether a feature may be on. The user's own setting still decides."""
        return self.flags.get(flag, True)

    @property
    def blocked(self) -> dict[str, tuple[str, ...] | None]:
        """Each blocked plugin, and which versions of it, or None for all."""
        return {
            plugin.id: None if plugin.versions is None else tuple(plugin.versions)
            for plugin in self.disabled_plugins
        }


DEFAULTS: Final = RemoteConfig(serial=0)
"""What Scout does when it has been told nothing: everything that shipped is on."""


def read(text: str | None) -> RemoteConfig:
    """The config in `text`, or the defaults when it makes no sense.

    All or nothing. Half of a file that could not be read is not something anybody
    signed.
    """
    if text is None or not text.strip():
        return DEFAULTS
    if len(text) > MOST_CHARACTERS:
        log.warning("remote.too_long")
        return DEFAULTS
    try:
        return RemoteConfig.model_validate_json(text)
    except ValidationError as error:
        log.warning("remote.unreadable", errors=error.error_count())
        return DEFAULTS


def from_environment() -> RemoteConfig:
    """What the shell left for this core, taken so that nothing it starts gets it."""
    return read(os.environ.pop(ENVIRONMENT, None))
