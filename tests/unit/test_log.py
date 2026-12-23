"""Tests for the masking rules (T0.13).

These are the tests for a security control, so they are written as the rules in
`04-security-privacy.md` §7 rather than as the functions in `scout.log`: a
secret must not appear at any level, content must not appear above DEBUG.
"""

from __future__ import annotations

import logging
from pathlib import Path

from structlog.typing import EventDict

from scout.log import REDACTED, configure_logging, get_logger, mask_sensitive


def mask(method: str, **event: object) -> EventDict:
    return mask_sensitive(None, method, {"event": "test", **event})


def test_a_secret_key_is_redacted_at_every_level() -> None:
    for method in ("debug", "info", "warning", "error", "critical"):
        masked = mask(method, api_key="sk-abcdefghijklmnopqrstuvwxyz")
        assert masked["api_key"] == REDACTED


def test_secret_shaped_key_names_are_caught() -> None:
    masked = mask(
        "info",
        provider_api_key="x",
        ipc_token="y",
        user_password="z",
        database_key="w",
    )

    assert all(
        masked[name] == REDACTED
        for name in ("provider_api_key", "ipc_token", "user_password", "database_key")
    )


def test_secret_ref_is_not_a_secret() -> None:
    """It names a Credential Manager entry; the key itself never leaves it."""
    masked = mask("info", secret_ref="scout/provider/groq")

    assert masked["secret_ref"] == "scout/provider/groq"


def test_a_transcript_is_dropped_above_debug_and_kept_at_debug() -> None:
    assert mask("info", transcript="open notepad")["transcript"] != "open notepad"
    assert mask("debug", transcript="open notepad")["transcript"] == "open notepad"


def test_tool_arguments_are_dropped_above_debug() -> None:
    assert mask("warning", arguments={"path": "C:/x"})["arguments"] != {"path": "C:/x"}


def test_a_key_shaped_value_is_redacted_whatever_the_field_is_called() -> None:
    masked = mask("debug", note="the provider returned sk-abcdefghijklmnopqrstuvwxyz for us")

    assert "sk-abcdefghijklmnopqrstuvwxyz" not in str(masked["note"])
    assert REDACTED in str(masked["note"])


def test_the_ipc_token_shape_is_redacted() -> None:
    token = "a" * 64
    masked = mask("info", url=f"ws://127.0.0.1:5000/?t={token}")

    assert token not in str(masked["url"])


def test_a_bearer_header_is_redacted() -> None:
    masked = mask("debug", header="Bearer abcdefghijklmnopqrstuvwxyz0123")

    assert "abcdefghijklmnopqrstuvwxyz0123" not in str(masked["header"])


def test_nested_secrets_are_found() -> None:
    masked = mask(
        "debug",
        arguments={"provider": {"name": "groq", "api_key": "gsk_abcdefghijklmnopqrst"}},
    )

    assert "gsk_abcdefghijklmnopqrst" not in str(masked["arguments"])


def test_secrets_inside_a_list_are_found() -> None:
    masked = mask("debug", items=["fine", {"token": "abc"}, "sk-abcdefghijklmnopqrstuvwx"])

    rendered = str(masked["items"])
    assert "sk-abcdefghijklmnopqrstuvwx" not in rendered
    assert "abc" not in rendered


def test_deep_nesting_terminates() -> None:
    """A cycle-free but very deep structure must not recurse without end."""
    deep: dict[str, object] = {"level": 0}
    node = deep
    for depth in range(1, 20):
        child: dict[str, object] = {"level": depth}
        node["child"] = child
        node = child

    assert mask("debug", payload=deep)["payload"] is not None


def test_ordinary_fields_are_left_alone() -> None:
    masked = mask("info", risk_tier=2, duration_ms=84, outcome="ok", module="scout.guard")

    assert masked["risk_tier"] == 2
    assert masked["duration_ms"] == 84
    assert masked["outcome"] == "ok"
    assert masked["module"] == "scout.guard"


def test_a_log_directory_gets_a_daily_file(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    configure_logging(logging.INFO, log_dir=log_dir, force=True)

    handlers = logging.getLogger().handlers
    assert log_dir.is_dir()
    assert any(getattr(handler, "when", "").upper().startswith("MIDNIGHT") for handler in handlers)
    assert any(getattr(handler, "backupCount", 0) == 14 for handler in handlers)

    logging.getLogger().handlers = []
    for handler in handlers:
        handler.close()


def test_a_log_line_reaches_the_file(tmp_path: Path) -> None:
    """The handler being configured is not the promise. The line arriving is.

    `04-security-privacy.md` §7 says logs are written to
    `%LOCALAPPDATA%\\Scout\\logs` and kept for 14 days; for a while the
    handler was installed correctly and structlog still printed straight to
    stderr, so the directory existed and stayed empty.
    """
    log_dir = tmp_path / "logs"
    configure_logging(logging.INFO, log_dir=log_dir, force=True)

    get_logger("test.file").info("probe.event", stt_ms=12.3)

    handlers = logging.getLogger().handlers
    for handler in handlers:
        handler.flush()
        handler.close()
    logging.getLogger().handlers = []

    written = (log_dir / "scout.log").read_text(encoding="utf-8")
    assert "probe.event" in written
    assert "stt_ms=12.3" in written
