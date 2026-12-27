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

import re
import tomllib
from dataclasses import dataclass
from enum import Enum, StrEnum
from pathlib import Path, PureWindowsPath
from typing import Annotated, Literal

import tomli_w
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from scout.log import SECRET_KEYS, get_logger
from scout.when import DEFAULT_ZONE

log = get_logger(__name__)

__all__ = [
    "ConfigError",
    "Settings",
    "WakeWordChoice",
    "WakeWordKind",
    "load_settings",
    "save_settings",
    "with_setting",
]


class ConfigError(Exception):
    """The settings file cannot be used as written."""


class WakeWordKind(StrEnum):
    """The three things `settings.wake_word` can mean (T1.4)."""

    OFF = "off"
    """Push-to-talk only. No detector is loaded and no audio is read."""

    BUNDLED = "bundled"
    """Whatever phrase Scout ships with."""

    CUSTOM = "custom"
    """A model the user trained or was given, kept in Scout's models folder."""


CUSTOM_PREFIX = "custom:"
MODEL_SUFFIX = ".onnx"


@dataclass(frozen=True, slots=True)
class WakeWordChoice:
    """A parsed `settings.wake_word` value.

    The stored value says what it means: `off`, `bundled`, or
    `custom:hey_scout_v1.onnx`. The prefix is not decoration — without it a
    file called `off.onnx` and the word "off" would be the same setting, and the
    settings screen would have to guess which the user meant.

    Parsing is here, in settings, rather than in the audio package, because this
    is a grammar rather than a model: nothing here touches a file, and
    `load_settings` must be able to reject a bad value without loading
    onnxruntime.
    """

    kind: WakeWordKind
    file: str | None = None
    """The file name, for a custom choice. None otherwise."""

    def __post_init__(self) -> None:
        if (self.kind is WakeWordKind.CUSTOM) != (self.file is not None):
            raise ValueError("a custom wake word needs a file, and only a custom one has one")

    @property
    def enabled(self) -> bool:
        return self.kind is not WakeWordKind.OFF

    def __str__(self) -> str:
        """The canonical setting value, as it is written back to the file."""
        if self.kind is WakeWordKind.CUSTOM:
            return f"{CUSTOM_PREFIX}{self.file}"
        return str(self.kind.value)

    @classmethod
    def parse(cls, value: str) -> WakeWordChoice:
        """Read a setting value.

        Raises:
            ValueError: The value is not one of the three forms. The message
                lists them, because a user who typed a phrase here — which is
                how the design spec talks about wake words — needs to be told
                what to write instead, not merely that they are wrong.
        """
        text = value.strip().lower()

        if text == WakeWordKind.OFF:
            return cls(WakeWordKind.OFF)
        if text == WakeWordKind.BUNDLED:
            return cls(WakeWordKind.BUNDLED)

        if text.startswith(CUSTOM_PREFIX):
            file = text[len(CUSTOM_PREFIX) :].strip()
            cls._check_file(file)
            return cls(WakeWordKind.CUSTOM, file)

        raise ValueError(
            f"{value!r} is not a wake-word choice. Use 'off', 'bundled', or "
            f"'custom:<file>{MODEL_SUFFIX}' naming a model in Scout's models folder."
        )

    @staticmethod
    def _check_file(file: str) -> None:
        if not file:
            raise ValueError(f"a custom wake word needs a file name: 'custom:<file>{MODEL_SUFFIX}'")
        if not file.endswith(MODEL_SUFFIX):
            raise ValueError(f"a wake-word model is an {MODEL_SUFFIX} file; {file!r} is not")
        # A model is code that runs on the user's machine. A custom one is the
        # user's own choice, but it is chosen from their models folder, not from
        # anywhere on the disk a settings file can point at.
        if Path(file).name != file or "\\" in file or "/" in file:
            raise ValueError(f"{file!r} must be a file name in Scout's models folder, not a path")


ScreenPixel = Annotated[int, Field(ge=-100_000, le=100_000)]


class Settings(BaseModel):
    """Everything the user can change that is not a secret.

    Defaults are the ones in the design spec; anything the spec leaves open is
    marked in the field description rather than guessed at silently.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    # Voice and language. `wake_word` is `off`, `bundled`, or
    # `custom:<file>.onnx`; see WakeWordChoice. Off, because the design spec makes
    # push-to-talk the default and the wake word something the user turns on: since
    # T3.36 "on" means an open microphone for as long as Scout runs.
    wake_word: str = "off"
    # The design spec's risk table: "wake word only when plugged in, unless the
    # user turns it on". An always-listening detector costs battery, so the
    # default protects a laptop that is not plugged in. T1.4 adds the rest of
    # the wake-word choice (bundled, custom, or off).
    wake_word_on_battery: bool = False
    # What the user speaks. Naming it halves the time transcription takes, because
    # the engine no longer works it out first (F2 §10). The screen offers auto,
    # English and Hinglish: `hi` gives Devanagari, which no phrase of a plugin is in.
    language: Literal["auto", "en", "hinglish", "hi"] = "auto"
    # Where the user is, for resolving "at six" and "kal shaam 6 baje" into an
    # instant (F14 §4.2). A zone name rather than an offset, so that a reminder
    # set before a daylight-saving change still fires at the hour it named --
    # and one `zoneinfo` can find, which on Windows means the `tzdata` package.
    timezone: str = DEFAULT_ZONE
    # Which Whisper weights to transcribe with. `base` is what `models.toml`
    # pins and what the 500-900 ms budget was measured against; a larger size
    # has to be pinned before it can be chosen, so asking for one Scout does
    # not have fails with the fetcher named rather than downloading weights
    # nobody reviewed (F2 §4.6).
    stt_model: Literal["tiny", "base", "small"] = "base"
    # Where transcription happens. `local` keeps the user's voice on their own
    # machine and is the default for that reason alone; `groq` is faster and
    # more accurate and sends the audio to a company, which is a choice only
    # the user gets to make (`04-security-privacy.md` §6).
    stt_engine: Literal["local", "groq"] = "local"
    hotkey: str = "ctrl+alt+space"

    # Which model answers. `F8-chat-and-qa.md` §7: "the provider is named in
    # settings and the active one is shown in the panel". The row in the
    # `providers` table holds the model, the base URL and the budget (ADR
    # 0003); this names which of those rows to use, and None means the one
    # marked `is_default`. A kind with no adapter yet -- `anthropic` --
    # is accepted and reported as unavailable at start-up rather
    # than rejected here, because the settings file is not the place to learn
    # which adapters this build happens to ship.
    provider: Literal["gemini", "groq", "openai_compat", "anthropic", "ollama"] | None = None

    # Keep what the user says on this laptop (F22): the model in Ollama and local
    # speech, whatever the two settings above name. They are left as they are, so
    # that turning this off brings them back.
    offline: bool = False

    # Offer one next step after some commands (F21).
    suggestions: bool = True

    # What a day of the model may cost, over every provider. A provider's own row
    # may name another figure. There is no value for "no limit": the point of it
    # is the loop nobody is watching (`04-security-privacy.md` §3).
    daily_token_budget: Annotated[int, Field(ge=1_000, le=100_000_000)] = 1_000_000

    # The only folders Scout may find, open or change files in (F19). None is
    # Documents, Downloads and Desktop, wherever Windows keeps them; an empty
    # list is no folder at all.
    file_folders: Annotated[tuple[str, ...], Field(max_length=20)] | None = None

    # Which releases to be offered (`07-quality.md` §6). The shell reads this one
    # from the file by itself, because it looks for an update whether or not the
    # core starts: a release whose core does not start is one to get away from.
    update_channel: Literal["stable", "beta"] = "stable"

    # How Scout sounds (F4). A short reply is one sentence aloud and a normal one is
    # two; the whole text is on the screen either way. Humour never touches a
    # failure (`00-product.md` §5).
    spoken_replies: bool = True
    speech_rate: Annotated[float, Field(ge=0.5, le=2.0)] = 1.0
    reply_length: Literal["short", "normal"] = "normal"
    humour: bool = True

    # Interface. Dark first (`08-design-system.md` §2).
    theme: Literal["system", "light", "dark"] = "dark"
    start_minimised: bool = True
    # Where the orb was left, in the screen's own pixels: its window's top left corner.
    # None is the corner it starts in (F9 §4.2).
    orb_position: tuple[ScreenPixel, ScreenPixel] | None = None
    # The two sounds that are not speech (08-design-system.md §6). Neither plays
    # while Scout is muted.
    chime_on_wake: bool = True
    chime_on_done: bool = True
    # The start-up briefing (F16): spoken and shown, shown only, or nothing.
    # The design spec gives no default; on, because a P1 feature that is off by
    # default is not shipped, and `silent` exists for a shared room.
    briefing: Literal["on", "silent", "off"] = "on"
    # Whether Scout starts when the user signs in. Written as a per-user Task
    # Scheduler entry rather than kept here alone (T2.40): the setting and the
    # entry can disagree -- somebody may remove the task in Windows -- so the
    # setting is what the user asked for and `scout.autostart` reports what
    # Windows actually has.
    start_at_login: bool = False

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

    # Privacy. The design spec calls masking "optional", which leaves the
    # default open; on is the only defensible one, because the cost of masking
    # a number that did not need it is a preview that reads oddly, and the cost
    # of not masking one that did is a phone number in somebody's model
    # provider's logs (`F12-explain-screen.md` §4.6).
    mask_sensitive: bool = True

    @field_validator("file_folders")
    @classmethod
    def _folders_on_this_computer(cls, value: tuple[str, ...] | None) -> tuple[str, ...] | None:
        """Whole paths on a local drive: not a share, and not relative to
        wherever the core happened to start."""
        for folder in value or ():
            path = PureWindowsPath(folder)
            if not re.fullmatch(r"[A-Za-z]:", path.drive) or path.root != "\\":
                raise ValueError("a folder must be a full path on this computer, like C:\\Work")
        return value

    @field_validator("wake_word")
    @classmethod
    def _canonical_wake_word(cls, value: str) -> str:
        """Reject a value the audio package could not act on, and tidy the rest."""
        return str(WakeWordChoice.parse(value))

    @property
    def speech_stays_here(self) -> bool:
        """Whether speech is transcribed on this laptop."""
        return self.offline or self.stt_engine == "local"

    @property
    def wake_word_choice(self) -> WakeWordChoice:
        """The wake-word setting, parsed. Always valid: the field validator saw it."""
        return WakeWordChoice.parse(self.wake_word)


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


def save_settings(config_file: Path, settings: Settings) -> None:
    """Write `config.toml` back out.

    Only the settings that differ from the defaults are written, so the file
    stays a record of what the user chose rather than a dump of every field --
    and a default that changes in a later version then reaches a user who never
    expressed an opinion about it.

    Raises:
        ConfigError: The file could not be written. The caller reports it; a
            setting that silently failed to save is the worst outcome.
    """
    chosen = {
        name: _toml_value(getattr(settings, name))
        for name, field in type(settings).model_fields.items()
        if getattr(settings, name) != field.default
    }
    try:
        config_file.parent.mkdir(parents=True, exist_ok=True)
        config_file.write_text(tomli_w.dumps(chosen), encoding="utf-8")
    except OSError as error:
        raise ConfigError(f"{config_file} could not be written: {error}") from error
    log.info("config.saved", settings=len(chosen))


def with_setting(settings: Settings, **changes: object) -> Settings:
    """`settings` with these fields changed, validated as a whole.

    `model_copy(update=...)` skips validation, which is how an invalid setting
    would reach the file. This goes back through the model.
    """
    raw = settings.model_dump()
    raw.update(changes)
    try:
        return Settings.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(f"that is not a valid setting: {exc}") from exc


def _toml_value(value: object) -> object:
    """TOML has no enums and no paths; everything else here it has."""
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, tuple):
        return list(value)
    if isinstance(value, Enum):
        return value.value
    return value
