"""What the settings screen is told, and what it may store (F18 settings screen §4, §6)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from scout.config import ConfigError, Settings, secret_ref_for, write_secret
from scout.preferences import APPLIES, NOT_SHOWN, listed, providers
from scout.setup import apply_setting
from scout.store import Connection, Store, apply_migrations, open_database

KEY = "3" * 64


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Iterator[Connection]:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, KEY)
    apply_migrations(opened, path)
    yield opened
    opened.close()


@pytest.fixture
def config_file(tmp_path: Path) -> Path:
    return tmp_path / "config.toml"


def test_ac1_every_setting_is_shown_or_is_left_out_on_purpose() -> None:
    fields = set(Settings.model_fields)
    shown = fields & set(APPLIES)
    assert shown | set(NOT_SHOWN) == fields
    assert not shown & set(NOT_SHOWN)


def test_ac1_the_values_are_the_ones_in_force(connection: Connection) -> None:
    apply_setting(connection, Settings(), "profile.display_name", "Gandharva")
    apply_setting(connection, Settings(), "retention.logs_days", 30)

    rows = {row.key: row for row in listed(connection, Settings(language="hinglish"))}

    assert set(rows) == set(APPLIES)
    assert rows["language"].value == "hinglish"
    assert rows["profile.display_name"].value == "Gandharva"
    assert rows["retention.logs_days"].value == 30
    assert rows["retention.conversations_days"].value == 90, "the default, not a blank"
    assert rows["timezone"].applies == "next_start"
    assert rows["mask_sensitive"].applies == "now"


def test_the_choices_the_user_asked_for_start_where_the_specs_say() -> None:
    chosen = Settings()
    assert chosen.language == "auto"
    assert chosen.humour is True
    assert chosen.spoken_replies is True
    assert chosen.speech_rate == 1.0
    assert chosen.reply_length == "normal"
    assert chosen.theme == "dark", "08-design-system.md §2"


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("retention.conversations_days", 6),
        ("retention.conversations_days", 0),
        ("retention.conversations_days", "30"),
        ("retention.conversations_days", True),
        ("retention.metrics_days", 6.5),
        ("retention.logs_days", -1),
        ("retention.logs_days", 40_000),
        ("retention.actions_days", 89),
        ("retention.conversations_days", 181),
        ("retention.conversations_days", None),
    ],
)
def test_ac3_how_long_things_are_kept_is_checked(
    connection: Connection, key: str, value: object
) -> None:
    """Below a week, or a log of actions that is shorter than the conversations.

    An unreadable value used to be stored and then ignored, so a screen would have
    shown one number while another applied.
    """
    with pytest.raises(ConfigError):
        apply_setting(connection, Settings(), key, value)

    assert Store(connection).settings.value(key, "untouched") == "untouched"


def test_everything_can_be_kept_for_good(connection: Connection) -> None:
    apply_setting(connection, Settings(), "retention.actions_days", None)
    apply_setting(connection, Settings(), "retention.conversations_days", None)

    rows = {row.key: row.value for row in listed(connection, Settings())}
    assert rows["retention.actions_days"] is None
    assert rows["retention.conversations_days"] is None


@pytest.mark.parametrize(
    ("typed", "stored"),
    [
        ("ctrl+alt+space", "ctrl+alt+space"),
        ("Shift+Ctrl+K", "ctrl+shift+k"),
        ("alt + space", "alt+space"),
        ("F9", "f9"),
        ("ctrl+f12", "ctrl+f12"),
    ],
)
def test_a_hotkey_is_stored_one_way(
    connection: Connection, config_file: Path, typed: str, stored: str
) -> None:
    _, value = apply_setting(connection, Settings(), "hotkey", typed, config_file=config_file)
    assert value == stored


@pytest.mark.parametrize(
    "typed",
    ["ctrl+space", "ctrl+c", "k", "shift+k", "space", "alt+f4", "ctrl+alt", "ctrl+alt+k+l", "", 7],
)
def test_a_hotkey_that_would_take_a_key_away_is_refused(
    connection: Connection, config_file: Path, typed: object
) -> None:
    """Held for a whole session, `ctrl+c` as Scout's key is copying that stops working."""
    with pytest.raises(ConfigError):
        apply_setting(connection, Settings(), "hotkey", typed, config_file=config_file)
    assert not config_file.exists()


def test_a_time_zone_has_to_exist(connection: Connection, config_file: Path) -> None:
    with pytest.raises(ConfigError, match="time zone"):
        apply_setting(connection, Settings(), "timezone", "Asia/Nowhere", config_file=config_file)


@pytest.mark.parametrize("key", ["max_steps", "request_timeout_s", "setup.completed", "ui.x"])
def test_a_setting_with_no_control_cannot_be_reached(connection: Connection, key: str) -> None:
    """`settings.set` comes over a socket: what no screen needs, it does not reach."""
    with pytest.raises(ConfigError, match="not a setting"):
        apply_setting(connection, Settings(), key, 1)


def test_a_refusal_is_one_sentence_and_does_not_repeat_the_value(
    connection: Connection, config_file: Path
) -> None:
    with pytest.raises(ConfigError) as refused:
        apply_setting(connection, Settings(), "theme", "s3cret-value", config_file=config_file)
    assert "s3cret-value" not in str(refused.value)
    assert "\n" not in str(refused.value)


# --- The models -------------------------------------------------------------


def test_ac5_a_provider_is_shown_with_whether_it_has_a_key_and_nothing_of_it(
    connection: Connection,
) -> None:
    write_secret(secret_ref_for("provider", "groq"), "gsk-not-a-real-key")

    shown = {one.kind: one for one in providers(connection)}

    assert shown["groq"].has_key is True
    assert shown["gemini"].has_key is False
    assert shown["ollama"].needs_key is False
    assert shown["anthropic"].supported is False
    assert shown["groq"].model, "the one Scout would use, before anybody chose"
    assert "not-a-real-key" not in repr(shown)


def test_an_address_of_the_user_s_own_can_be_given(connection: Connection) -> None:
    given = {"model": "llama-3", "address": "https://models.example.com/v1"}
    apply_setting(connection, Settings(), "provider.openai_compat", given)

    shown = {one.kind: one for one in providers(connection)}["openai_compat"]
    assert (shown.model, shown.address) == ("llama-3", "https://models.example.com/v1")

    apply_setting(connection, Settings(), "provider.openai_compat", {**given, "model": "llama-4"})
    rows = [row for row in Store(connection).providers.all() if row.kind == "openai_compat"]
    assert [row.model for row in rows] == ["llama-4"], "changed, not added again"


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        ("openai_compat", {"model": "m", "address": "http://models.example.com"}),
        ("openai_compat", {"model": "m", "address": "https://me:pass@models.example.com"}),
        ("openai_compat", {"model": "m", "address": "https://models.example.com/?key=1"}),
        ("openai_compat", {"model": "m", "address": "file:///c:/x"}),
        ("openai_compat", {"model": "m", "address": None}),
        ("openai_compat", {"model": "", "address": "https://models.example.com"}),
        ("openai_compat", {"model": "a b", "address": "https://models.example.com"}),
        ("openai_compat", {"model": "m", "address": "https://models.example.com", "key": "x"}),
        ("gemini", {"model": "m", "address": "https://models.example.com"}),
        ("nobody", {"model": "m", "address": None}),
        ("groq", "a-model"),
    ],
)
def test_where_the_words_and_the_key_go_is_checked(
    connection: Connection, kind: str, value: object
) -> None:
    """The key travels in every request, so only an encrypted address or this laptop,
    and a company Scout knows keeps its own."""
    with pytest.raises(ConfigError):
        apply_setting(connection, Settings(), f"provider.{kind}", value)
    assert Store(connection).providers.of_kind(kind) is None


def test_ollama_may_be_on_this_laptop_without_encryption(connection: Connection) -> None:
    given = {"model": "qwen3:4b", "address": "http://127.0.0.1:11434"}
    apply_setting(connection, Settings(), "provider.ollama", given)
    assert {one.kind: one for one in providers(connection)}["ollama"].model == "qwen3:4b"
