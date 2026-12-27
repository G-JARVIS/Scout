"""First-run setup: what is still missing, and writing down each answer (T2.41).

`07-quality.md` §12 lists seven steps and a target of **ten minutes**:

1. Run the installer.
2. Enter your name and language.
3. Choose a hotkey and test the microphone.
4. Paste a free API key (with a link to get one) or pick offline mode.
5. Wait for the models to download.
6. Read a short explanation of permissions and privacy.
7. Try a demo command.

Steps 2 to 7 are the shell's screens and this module is what they write to.
Three stores are involved and the division is not arbitrary:

- **`config.toml`** holds what the user chose about how Scout behaves -- the
  hotkey, the language, the wake word (`06-data-model.md` §1).
- **the `profile` row** holds who they are: the display name the panel greets
  them by, and the language the transcriber is biased towards.
- **the `settings` table** holds the rest, including the one row this module
  adds: when setup was finished, and by which version.

A provider key is in none of them. It goes to Windows Credential Manager
through `scout keys set --stdin`, which the shell runs as a child process: the
IPC protocol says "secrets are **never** sent over IPC" (§8), and a key typed
into the shell has to reach the keyring without passing through a frame.

What `status()` reports is deliberately not "has the user seen the wizard". It
is what is actually missing -- no name, no provider and no offline choice, no
models -- so a half-finished setup, or one undone by a user who removed their
key, is noticed rather than remembered.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final, Literal

from scout.brain.configure import KINDS
from scout.config import (
    ConfigError,
    Settings,
    app_paths,
    save_settings,
    secret_exists,
    secret_ref_for,
    with_setting,
)
from scout.log import get_logger
from scout.models import Model, missing, required
from scout.preferences import APPLIES, PROVIDER_PREFIX, checked, keep_provider, keep_window
from scout.store import Connection, Store
from scout.store.retention import WINDOW_KEYS
from scout.version import core_version

__all__ = [
    "COMPLETED_KEY",
    "PROFILE_KEYS",
    "Model",
    "Status",
    "apply_setting",
    "complete",
    "status",
]

log = get_logger(__name__)

COMPLETED_KEY: Final = "setup.completed"
"""The `settings` row: `{"version": "0.0.1", "at": "2026-12-26T09:30:00Z"}`."""

PROFILE_KEYS: Final = ("profile.display_name", "profile.language")
"""Keys that belong to the single `profile` row rather than to a settings store."""

REFUSED: Final = "That cannot be used for this setting."
"""What the user reads. What was typed is not repeated, here or in a log."""

REASONS: Final = {"file_folders": r"A folder has to be a full path on this computer, like C:\Work."}
"""Where the user can do better than try again."""

Step = Literal["name", "provider", "models", "privacy", "demo"]
"""The steps the core can tell are outstanding.

§12's "choose a hotkey and test the microphone" is not here, and deliberately:
a hotkey always has a value (the default) and a microphone test leaves no
trace, so neither is something the core can find missing. The shell shows both
while `completed_version` is null, along with the privacy screen and the demo.
"""


@dataclass(frozen=True, slots=True)
class Status:
    """What first-run setup still needs, as the shell asks for it."""

    completed_version: str | None
    display_name: str
    provider: str | None
    has_key: bool
    offline: bool
    models_missing: tuple[str, ...]
    models_total: int
    needs_no_key: bool = False
    """The provider is an Ollama the user has set up, here or on another computer."""

    @property
    def needs_name(self) -> bool:
        return not self.display_name.strip()

    @property
    def needs_provider(self) -> bool:
        """True until there is a key, or a model that needs none.

        Naming Ollama is not enough: until T3.14 setup took that for an answer, and
        left the user with a Scout that had no model.
        """
        return not (self.has_key or self.offline or self.needs_no_key)

    @property
    def needs_models(self) -> bool:
        return bool(self.models_missing)

    @property
    def done(self) -> bool:
        """Whether setup is finished *now*, not whether it was once.

        A user who removed their key, or a machine whose models folder was
        cleared, is a machine that needs setting up again -- and a wizard that
        only remembered being finished would leave them with an app that cannot
        answer anything and no screen that says why.
        """
        return not (self.needs_name or self.needs_provider or self.needs_models)

    @property
    def remaining(self) -> tuple[Step, ...]:
        """The steps still to do, in the order §12 puts them."""
        steps: list[Step] = []
        if self.needs_name:
            steps.append("name")
        if self.needs_provider:
            steps.append("provider")
        if self.needs_models:
            steps.append("models")
        if self.completed_version is None:
            # The reading and the demo are not state anyone can detect
            # afterwards, so they are owed exactly once: until setup has been
            # marked complete, they are still to come.
            steps.extend(("privacy", "demo"))
        return tuple(steps)


def status(
    connection: Connection,
    settings: Settings,
    *,
    models: Sequence[Model] | None = None,
    models_missing: Sequence[str] | None = None,
) -> Status:
    """Read what setup still needs from the three places it is recorded.

    Args:
        connection: The open store. Read on the caller's own thread, because a
            SQLite connection belongs to the thread that made it -- which is
            why the model check is a separate argument rather than happening
            here.
        settings: The settings file, for the provider.
        models: Which models the app needs; the pinned list by default.
        models_missing: The names already known to be missing. Passed by the
            core, which verifies digests in a worker thread: hashing 145 MB of
            weights is not something to do on the event loop, and the store
            cannot be read from that thread.
    """
    store = Store(connection)
    profile = store.profile.current()
    completed = store.settings.value(COMPLETED_KEY)
    wanted = list(models) if models is not None else required()
    absent = (
        tuple(models_missing)
        if models_missing is not None
        else tuple(model.name for model in missing(wanted))
    )
    provider = settings.provider

    return Status(
        completed_version=_version_of(completed),
        display_name="" if profile is None else profile.display_name,
        provider=provider,
        has_key=_any_key(provider),
        offline=settings.offline,
        needs_no_key=provider == "ollama" and store.providers.of_kind("ollama") is not None,
        models_missing=absent,
        models_total=len(wanted),
    )


def _version_of(completed: object) -> str | None:
    if isinstance(completed, dict):
        version = completed.get("version")
        return str(version) if version else None
    return None


def _any_key(provider: str | None) -> bool:
    """Whether a key is stored for the chosen provider, or for any of them.

    Any, when nothing is chosen: a user who pasted a Gemini key and never
    touched the provider setting has done step 4, and the default provider row
    is what decides which key is used (ADR 0003).
    """
    kinds = [provider] if provider else list(KINDS)
    return any(secret_exists(secret_ref_for("provider", kind)) for kind in kinds if kind)


def apply_setting(
    connection: Connection,
    settings: Settings,
    key: str,
    value: object,
    *,
    config_file: Path | None = None,
) -> tuple[Settings, object]:
    """Write one answer to wherever it belongs.

    Returns:
        The settings after the change, and the value as it was stored -- which
        the caller sends back as `settings.changed`.

    Raises:
        ConfigError: The key is not one the shell may set, or the value is not
            valid for it. Rejected rather than coerced: a settings screen that
            silently stores something else is a settings screen that lies.
    """
    if key in PROFILE_KEYS:
        return settings, _apply_to_profile(connection, key, value)

    if key in type(settings).model_fields and key in APPLIES:
        value = checked(key, value)
        try:
            updated = with_setting(settings, **{key: value})
        except ConfigError as error:
            # The reason the model gives quotes the value, and is several lines.
            raise ConfigError(REASONS.get(key, REFUSED)) from error
        save_settings(config_file or app_paths().config_file, updated)
        log.info("setup.setting_saved", key=key)
        return updated, getattr(updated, key)

    if key in WINDOW_KEYS.values():
        kept = keep_window(connection, key, value)
        log.info("setup.setting_saved", key=key)
        return settings, kept

    if key.startswith(PROVIDER_PREFIX):
        given = keep_provider(connection, key.removeprefix(PROVIDER_PREFIX), value)
        log.info("setup.setting_saved", key=key)
        return settings, given

    raise ConfigError(f"{key} is not a setting the shell may change")


def _apply_to_profile(connection: Connection, key: str, value: object) -> str:
    store = Store(connection)
    profile = store.profile.current()
    if profile is None:
        raise ConfigError("there is no profile row to change; the database is not set up")

    field = key.split(".", 1)[1]
    text = str(value).strip()
    if field == "display_name" and not text:
        raise ConfigError("a name cannot be empty")
    try:
        store.profile.put(profile.model_copy(update={field: text}))
    except ValueError as error:
        raise ConfigError(REFUSED) from error
    log.info("setup.profile_saved", field=field)
    return text


def complete(connection: Connection) -> dict[str, str]:
    """Mark setup finished, with the version that finished it.

    The version matters: a later release that adds a step -- a new permission,
    a new model -- can tell a profile that never saw it from one that did.
    """
    record = {"version": core_version(), "at": datetime.now(UTC).isoformat(timespec="seconds")}
    Store(connection).settings.set_value(COMPLETED_KEY, record)
    log.info("setup.completed", version=record["version"])
    return record
