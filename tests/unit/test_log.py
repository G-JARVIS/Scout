"""Tests for the masking rules (T0.13).

These are the tests for a security control, so they are written as the rules in
`04-security-privacy.md` §7 rather than as the functions in `scout.log`: a
secret must not appear at any level, content must not appear above DEBUG.
"""

from __future__ import annotations

import ast
import asyncio
import logging
from collections.abc import Iterator
from pathlib import Path

import pytest
import structlog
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


# --- Text that came from somewhere else (T2.70) ------------------------------

CANARY = "canary-7431"


def _raise_quoting(text: str) -> None:
    empty: dict[str, str] = {}
    try:
        empty[text]
    except KeyError as inner:
        raise ValueError(f"input_value='{text}'") from inner


@pytest.fixture
def log_file(tmp_path: Path) -> Iterator[Path]:
    """Scout's real log, in a folder of its own, and the handlers put back."""
    root = logging.getLogger()
    before = root.handlers, root.level
    configure_logging(logging.INFO, log_dir=tmp_path, force=True)
    yield tmp_path / "scout.log"
    for handler in root.handlers:
        handler.close()
    root.handlers, root.level = before


def test_an_exceptions_text_stays_out_of_the_log(log_file: Path) -> None:
    """A validation error quotes its input, and the input is what the user said."""
    try:
        _raise_quoting(CANARY)
    except ValueError as error:
        get_logger("scout.bus").exception("bus.subscriber_failed", message=str(error), cause=error)

    written = log_file.read_text(encoding="utf-8")
    assert CANARY not in written
    # What somebody mending it needs is all still there.
    assert "bus.subscriber_failed" in written
    assert "ValueError" in written
    assert "KeyError" in written
    assert "test_log.py" in written


@pytest.mark.parametrize("name", ["message", "problem", "error", "reason", "detail"])
def test_a_sentence_in_a_field_for_one_is_dropped(name: str) -> None:
    assert CANARY not in str(mask("warning", **{name: f"could not read {CANARY} at all"})[name])
    assert CANARY in str(mask("debug", **{name: f"could not read {CANARY} at all"})[name])


@pytest.mark.parametrize("value", ["TimeoutError", "no_default_row", "utf-8", 5, None])
def test_a_code_in_one_of_those_fields_is_kept(value: object) -> None:
    assert mask("warning", reason=value)["reason"] == value


def test_an_exception_is_logged_as_its_type() -> None:
    assert mask("warning", problem=OSError(CANARY))["problem"] == "OSError"
    assert mask("warning", tried=[OSError(CANARY)])["tried"] == ["OSError"]
    assert CANARY in str(mask("debug", problem=OSError(CANARY))["problem"])


def test_a_librarys_own_log_lines_carry_no_text_either(log_file: Path) -> None:
    """Its words are not Scout's to vouch for: a URL, a frame, a task's repr."""
    try:
        _raise_quoting(CANARY)
    except ValueError:
        logging.getLogger("websockets.server").exception("bad frame %s", CANARY)
    logging.getLogger("httpx").warning(f"POST https://x.invalid/?q={CANARY}")

    written = log_file.read_text(encoding="utf-8")
    assert CANARY not in written
    assert "websockets.server" in written
    assert "ValueError" in written
    assert "httpx" in written


async def test_a_task_nobody_waited_for_does_not_leak_either(log_file: Path) -> None:
    async def fails() -> None:
        raise ValueError(CANARY)

    task = asyncio.ensure_future(fails())
    await asyncio.wait([task])
    asyncio.get_running_loop().call_exception_handler(
        {"message": "Task exception was never retrieved", "exception": task.exception(), "f": task}
    )

    written = await asyncio.to_thread(log_file.read_text, encoding="utf-8")
    assert "asyncio" in written
    assert CANARY not in written


def test_no_caller_turns_an_exception_into_text_to_log_it() -> None:
    """The filter drops a sentence, so `problem=str(error)` logs nothing useful.
    Passing the exception itself logs its type, and the whole of it at DEBUG."""
    root = Path(__file__).resolve().parents[2]
    sources = [*(root / "core" / "src").rglob("*.py"), *(root / "plugins").rglob("*.py")]
    found = [
        f"{path.relative_to(root)}:{call.lineno}"
        for path in sources
        for handler in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(handler, ast.ExceptHandler) and handler.name
        for call in ast.walk(handler)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and isinstance(call.func.value, ast.Name)
        and call.func.value.id == "log"
        and call.func.attr != "debug"
        for keyword in call.keywords
        if isinstance(keyword.value, ast.Call)
        and isinstance(keyword.value.func, ast.Name)
        and keyword.value.func.id == "str"
        and any(
            isinstance(node, ast.Name) and node.id == handler.name
            for node in ast.walk(keyword.value)
        )
    ]
    assert found == []


def test_a_logger_already_in_use_is_still_heard_by_a_test(tmp_path: Path) -> None:
    """Or every test that says something was not logged can pass by being deaf."""
    log = get_logger("test.heard")
    for folder in ("one", "two"):
        configure_logging(logging.INFO, log_dir=tmp_path / folder, force=True)
        log.info("used")
        for handler in logging.getLogger().handlers:
            handler.close()
        logging.getLogger().handlers = []

    with structlog.testing.capture_logs() as logged:
        log.info("heard")

    assert [line["event"] for line in logged] == ["heard"]


@pytest.mark.parametrize("turn", ["quietens it", "still hears"])
def test_one_test_cannot_quieten_the_next(turn: str) -> None:
    """Run twice: the second time is the test."""
    with structlog.testing.capture_logs() as logged:
        get_logger("test.next").info("heard")
    assert logged, turn

    configure_logging(logging.WARNING, force=True)
