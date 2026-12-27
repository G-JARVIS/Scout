"""What the settings screen shows, and what it may store (F18 settings screen).

`scout.setup.apply_setting` writes an answer where it belongs. This module says
which answers there are, whether a change applies at once, and what is refused
although it has the right type: a hotkey that would take Ctrl+C away, a window
shorter than a week, an address the key would travel to unencrypted.

The checks are here and not on `Settings`, because a file edited by hand must not
stop Scout from starting, while a screen must not store what will not be used.
"""

from __future__ import annotations

import re
import uuid
from typing import Annotated, Final, Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from scout.brain.configure import BASE_URLS, KINDS, MODELS, SUPPORTED
from scout.brain.ollama import OLLAMA_URL, is_this_laptop
from scout.config import ConfigError, Settings, secret_exists, secret_ref_for
from scout.ipc.messages import ProviderSetting, SettingValue
from scout.store import Connection, Store
from scout.store.models import Provider
from scout.store.retention import WINDOW_KEYS, windows_from_settings

__all__ = [
    "APPLIES",
    "NOT_SHOWN",
    "PROVIDER_PREFIX",
    "checked",
    "keep_provider",
    "keep_window",
    "listed",
    "providers",
]

Applies = Literal["now", "next_start"]

NAME: Final = "profile.display_name"

APPLIES: Final[dict[str, Applies]] = {
    NAME: "now",
    "language": "now",
    "timezone": "next_start",
    "hotkey": "now",
    "theme": "now",
    "orb_position": "now",
    "start_at_login": "now",
    "start_minimised": "next_start",
    "briefing": "next_start",
    "suggestions": "now",
    "update_channel": "now",
    "spoken_replies": "now",
    "speech_rate": "now",
    "reply_length": "now",
    "humour": "now",
    "chime_on_wake": "now",
    "chime_on_done": "now",
    "stt_engine": "now",
    "wake_word": "now",
    "wake_word_on_battery": "now",
    "provider": "now",
    "offline": "now",
    "daily_token_budget": "now",
    "mask_sensitive": "now",
    "file_folders": "now",
    **dict.fromkeys(WINDOW_KEYS.values(), "now"),
}
"""Every setting with a control, and when a change to it is in force."""

NOT_SHOWN: Final[dict[str, str]] = {
    "stt_model": "one size is pinned; another has to be pinned before it can be chosen",
    "max_steps": "a limit for safety, not a preference",
    "request_timeout_s": "a limit for safety, not a preference",
    "plugin_timeout_s": "a limit for safety, not a preference",
    "confirm_timeout_s": "a limit for safety, not a preference",
    "silence_ms": "tuned against recordings, not by hand",
    "capture_seconds": "tuned against recordings, not by hand",
}
"""Settings a screen has no control for, so the shell cannot write them either."""

PROVIDER_PREFIX: Final = "provider."


def listed(connection: Connection, settings: Settings) -> tuple[SettingValue, ...]:
    """Every setting as it is now. Nothing here is a secret, or says one."""
    store = Store(connection)
    profile = store.profile.current()
    windows = windows_from_settings(connection)
    values: dict[str, object] = {
        **settings.model_dump(mode="json"),
        NAME: "" if profile is None else profile.display_name,
        **{key: getattr(windows, name) for name, key in WINDOW_KEYS.items()},
    }
    return tuple(
        SettingValue(key=key, value=values[key], applies=applies)
        for key, applies in APPLIES.items()
    )


def providers(connection: Connection) -> tuple[ProviderSetting, ...]:
    """Each kind of model: where it is, and whether it has a key."""
    rows = Store(connection).providers
    shown = []
    for kind in KINDS:
        row = rows.of_kind(kind)
        known = OLLAMA_URL if kind == "ollama" else BASE_URLS.get(kind)
        shown.append(
            ProviderSetting(
                kind=kind,
                model=MODELS.get(kind) if row is None else row.model,
                address=known if row is None else row.base_url or known,
                has_key=secret_exists(secret_ref_for("provider", kind)),
                needs_key=kind != "ollama",
                supported=kind in SUPPORTED,
            )
        )
    return tuple(shown)


# --- What is refused --------------------------------------------------------


def checked(key: str, value: object) -> object:
    """The value to store for a field of `Settings`, or a reason not to."""
    if key == "hotkey":
        return _hotkey(value)
    if key == "timezone":
        return _zone(value)
    return value


MODIFIERS: Final = ("ctrl", "alt", "shift")
COMMAND_BOX: Final = "ctrl+space"


def _hotkey(value: object) -> str:
    """One spelling for a hotkey: `ctrl+alt+shift+key`.

    Scout holds the key for as long as it runs, and nothing else gets it. So it
    needs two of the modifiers, unless it is a function key or space.
    """
    parts = [part.strip().lower() for part in value.split("+")] if isinstance(value, str) else []
    held = [name for name in MODIFIERS if name in parts]
    keys = [part for part in parts if part not in MODIFIERS]
    if len(keys) != 1 or len(held) + 1 != len(parts):
        raise ConfigError("A hotkey is one key together with Ctrl, Alt or Shift.")
    chosen = "+".join([*held, keys[0]])

    function = re.fullmatch(r"f([1-9]|1[0-9]|2[0-4])", keys[0]) is not None
    if not function and re.fullmatch(r"space|[a-z0-9]", keys[0]) is None:
        raise ConfigError("Use a letter, a number, Space or a function key.")
    if chosen == COMMAND_BOX:
        raise ConfigError("Ctrl+Space already opens the command box.")
    if chosen == "alt+f4":
        raise ConfigError("Alt+F4 closes windows.")
    free = function or (keys[0] == "space" and held not in ([], ["shift"]))
    if not free and len(held) < 2:  # noqa: PLR2004 - two of Ctrl, Alt and Shift
        raise ConfigError("Other apps use that. Add another of Ctrl, Alt or Shift.")
    return chosen


def _zone(value: object) -> str:
    try:
        return ZoneInfo(str(value)).key
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ConfigError("Scout does not know that time zone.") from None


WEEK: Final = 7
LONGEST: Final = 36_500


def keep_window(connection: Connection, key: str, value: object) -> int | None:
    """Store how long one kind of thing is kept. None is for good.

    The log of what Scout did is never shorter than the conversations it explains.
    """
    days = value if isinstance(value, int) and not isinstance(value, bool) else None
    if value is not None and (days is None or not WEEK <= days <= LONGEST):
        raise ConfigError("Choose 7 days or more, or to keep it for good.")

    windows = windows_from_settings(connection)
    actions, talk = windows.actions_days, windows.conversations_days
    if key == WINDOW_KEYS["actions_days"]:
        actions = days
    elif key == WINDOW_KEYS["conversations_days"]:
        talk = days
    if actions is not None and (talk is None or talk > actions):
        raise ConfigError(
            "The log of what Scout did has to be kept at least as long as conversations."
        )
    Store(connection).settings.set_value(key, days)
    return days


class _Where(BaseModel):
    """What the user gives for a provider. Never a key."""

    model_config = ConfigDict(extra="forbid", strict=True)

    model: Annotated[str, Field(max_length=200, pattern=r"^\S+$")]
    address: Annotated[str, Field(max_length=500)] | None


def keep_provider(connection: Connection, kind: str, value: object) -> dict[str, str | None]:
    """Store which model a provider uses, and where it is."""
    if kind not in KINDS:
        raise ConfigError(f"{kind} is not a setting the shell may change")
    try:
        given = _Where.model_validate(value)
    except ValidationError:
        raise ConfigError("Give the name of a model, without spaces.") from None

    address = given.address
    if kind in {"openai_compat", "ollama"}:
        _refuse_address(address)
    elif address not in {None, BASE_URLS.get(kind)}:
        raise ConfigError("That company's address cannot be changed.")
    else:
        address = BASE_URLS.get(kind)

    rows = Store(connection).providers
    row = rows.of_kind(kind)
    if row is None:
        rows.add(
            Provider(
                id=str(uuid.uuid4()),
                kind=kind,
                model=given.model,
                base_url=address,
                secret_ref=None if kind == "ollama" else secret_ref_for("provider", kind),
            )
        )
    else:
        rows.update(row.id, model=given.model, base_url=address)
    return {"model": given.model, "address": address}


def _refuse_address(address: str | None) -> None:
    """The key and the words go there, so it is this laptop or it is encrypted."""
    try:
        parts = urlsplit(address or "")
        local = is_this_laptop(address or "") and parts.scheme == "http"
        plain = not (parts.username or parts.password or parts.query or parts.fragment)
        fine = bool(parts.hostname) and plain and (local or parts.scheme == "https")
    except ValueError:
        fine = False
    if not fine:
        raise ConfigError("The address has to begin with https://, and hold no name or password.")
