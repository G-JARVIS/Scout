"""Structured logging for the core service (T0.13).

`04-security-privacy.md` §7 is a table of three rows, and this module is those
three rows in code:

| Level | May contain |
| --- | --- |
| INFO and above | Event names, module, timings, outcome, risk tier, confirmation, type of error |
| DEBUG | Transcripts and tool arguments, with sensitive fields masked |
| Never, at any level | API keys, the database key, raw audio, unmasked arguments |

So masking is not advice to callers, it is a processor in the chain: a caller
that logs a transcript at INFO gets it dropped, and one that logs an API key
gets it redacted at any level. A rule a caller has to remember is a rule that
gets forgotten at 2am.

Log output goes to **stderr** and, once `configure_logging` is given a
directory, to a daily file kept 14 days (`06-data-model.md`). Standard output is
reserved for the IPC port handshake line in `05-ipc-protocol.md` §2, so nothing
else may be written there.
"""

from __future__ import annotations

import logging
import logging.handlers
import re
import sys
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final

import structlog
from structlog.typing import EventDict, WrappedLogger

__all__ = [
    "REDACTED",
    "close_log_file",
    "configure_logging",
    "get_logger",
    "mask_sensitive",
]

REDACTED: Final = "[redacted]"
_TRUNCATED: Final = "[dropped at this level]"
LOG_RETENTION_DAYS: Final = 14
LOGGER_NAME: Final = "scout"

# Never logged, at any level: the value is replaced before it reaches a sink.
SECRET_KEYS: Final[frozenset[str]] = frozenset(
    {
        "api_key",
        "apikey",
        "authorization",
        "credential",
        "db_key",
        "database_key",
        "key",
        "passphrase",
        "password",
        "secret",
        "secret_value",
        "token",
    }
)

# Allowed at DEBUG, dropped above it. These are the request's content, not its
# shape: what the user said and what a tool was asked to do.
CONTENT_KEYS: Final[frozenset[str]] = frozenset(
    {
        "arguments",
        "clipboard",
        "prompt",
        "screen_text",
        "text",
        "transcript",
        "utterance",
    }
)

# Free text about what went wrong. An exception quotes what it was given -- a
# validation error prints the transcript it rejected -- so above DEBUG these
# hold a name for the problem and never a sentence (T2.70). An exception passed
# as itself is logged as its type.
FREE_TEXT_KEYS: Final[frozenset[str]] = frozenset(
    {"detail", "error", "message", "problem", "reason"}
)
_NAME: Final = re.compile(r"[A-Za-z][\w.-]{0,63}")

# Values that are a secret whatever they are called. A provider key pasted into
# a URL or an error message still has to go.
SECRET_PATTERNS: Final[tuple[re.Pattern[str], ...]] = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),  # OpenAI style
    re.compile(r"\bgsk_[A-Za-z0-9_-]{16,}"),  # Groq style
    re.compile(r"\bAIza[A-Za-z0-9_-]{16,}"),  # Google style
    re.compile(r"\b(?:ghp|gho|ghs|github_pat)_[A-Za-z0-9_]{16,}"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._-]{16,}", re.IGNORECASE),
    re.compile(r"\b[0-9a-f]{64}\b"),  # the IPC token and anything shaped like it
)

_MAX_DEPTH: Final = 6


def _scrub_text(value: str) -> str:
    for pattern in SECRET_PATTERNS:
        value = pattern.sub(REDACTED, value)
    return value


def _is_secret_key(key: str) -> bool:
    lowered = key.lower()
    if lowered in SECRET_KEYS:
        return True
    # `provider_api_key`, `ipc_token`, `user_password` and the like. `secret_ref`
    # is deliberately not a secret: it is the *name* of a Credential Manager
    # entry, and knowing which drawer a key is in is not knowing the key.
    return lowered != "secret_ref" and any(
        lowered.endswith(f"_{name}") or lowered.startswith(f"{name}_") for name in SECRET_KEYS
    )


def _mask_value(value: object, *, is_debug: bool, depth: int = 0) -> object:
    if depth >= _MAX_DEPTH:
        return REDACTED
    if isinstance(value, BaseException):
        return _scrub_text(f"{type(value).__name__}: {value}") if is_debug else type(value).__name__
    if isinstance(value, str):
        return _scrub_text(value)
    if isinstance(value, dict):
        return {
            str(key): (
                REDACTED
                if _is_secret_key(str(key))
                else _mask_value(item, is_debug=is_debug, depth=depth + 1)
            )
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple, set)):
        return [_mask_value(item, is_debug=is_debug, depth=depth + 1) for item in value]
    return value


def mask_sensitive(
    _logger: WrappedLogger,
    method_name: str,
    event_dict: EventDict,
) -> EventDict:
    """Apply §7's table to one event, in place of trusting the caller.

    Secret-looking keys are redacted at every level. Content keys survive only
    at DEBUG. Secret-looking *values* are redacted wherever they appear, however
    deeply nested and whatever the key is called.
    """
    is_debug = method_name.lower() in {"debug", "log"}

    for key in list(event_dict):
        if _is_secret_key(key):
            event_dict[key] = REDACTED
        elif (key in CONTENT_KEYS and not is_debug) or (
            key in FREE_TEXT_KEYS and not is_debug and _is_sentence(event_dict[key])
        ):
            event_dict[key] = _TRUNCATED
        else:
            event_dict[key] = _mask_value(event_dict[key], is_debug=is_debug)

    return event_dict


def _is_sentence(value: object) -> bool:
    return isinstance(value, str) and _NAME.fullmatch(value) is None


def _where_it_failed(error: BaseException | None, *, is_debug: bool) -> str:
    """A traceback: every frame and every type, and above DEBUG no message."""
    if is_debug and error is not None:
        return _scrub_text("".join(traceback.format_exception(error)).rstrip())
    parts: list[str] = []
    seen: set[int] = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        frames = "".join(traceback.format_tb(error.__traceback__))
        parts.append(f"{frames}{type(error).__name__}")
        error = error.__cause__ or (None if error.__suppress_context__ else error.__context__)
    # The first failure first, as Python prints it.
    return "\n\nled to:\n\n".join(reversed(parts))


def render_exception(_logger: WrappedLogger, method_name: str, event_dict: EventDict) -> EventDict:
    """Turn `exc_info` into text here, before the renderer does it whole."""
    exc_info = event_dict.pop("exc_info", None)
    if not exc_info:
        return event_dict
    if isinstance(exc_info, BaseException):
        error: BaseException | None = exc_info
    elif isinstance(exc_info, tuple):
        error = exc_info[1]
    else:
        error = sys.exception()
    if error is not None:
        is_debug = method_name.lower() in {"debug", "log"}
        event_dict["exception"] = _where_it_failed(error, is_debug=is_debug)
    return event_dict


class _Formatter(logging.Formatter):
    """What reaches the file, for Scout's own lines and for a library's.

    Scout's arrive already rendered. A library's have been through none of the
    rules above, and its words are not Scout's to vouch for -- a request's URL,
    a frame it could not read, a task printed with its exception -- so above
    DEBUG it is only said that it spoke, from where, and what it caught.
    """

    def format(self, record: logging.LogRecord) -> str:
        if record.name == LOGGER_NAME:
            return record.getMessage()
        is_debug = record.levelno <= logging.DEBUG
        said = f": {_scrub_text(record.getMessage())}" if is_debug else ""
        line = (
            f"{self.formatTime(record)} [{record.levelname.lower()}] "
            f"{record.name} {record.module}:{record.lineno}{said}"
        )
        error = record.exc_info[1] if record.exc_info else None
        return line if error is None else f"{line}\n{_where_it_failed(error, is_debug=is_debug)}"


def _file_handler(directory: Path) -> logging.Handler:
    """A daily log file, kept for the retention `04-security-privacy.md` sets."""
    directory.mkdir(parents=True, exist_ok=True)
    return logging.handlers.TimedRotatingFileHandler(
        directory / "scout.log",
        when="midnight",
        backupCount=LOG_RETENTION_DAYS,
        encoding="utf-8",
        delay=True,
    )


def configure_logging(
    level: int = logging.INFO,
    *,
    log_dir: Path | None = None,
    force: bool = False,
) -> None:
    """Configure structlog once for the process.

    Args:
        level: Minimum level to emit. Anything below it is dropped cheaply.
        log_dir: Where the daily log file goes. ``None`` keeps logging on
            stderr alone, which is what tests and a bare ``python -m scout``
            want.
        force: Reconfigure even if structlog is already configured. Left false
            so that a test harness which installed its own processors (for
            example ``structlog.testing.capture_logs``) keeps them.
    """
    if structlog.is_configured() and not force:
        return

    # With a log directory, the rendered line goes through the standard
    # library so that the rotating file handler actually receives it, and a
    # stderr handler keeps the console output. Printing straight to stderr —
    # which is what a bare `python -m scout` wants — would leave the file
    # empty, however correctly the handler was configured.
    factory: Callable[..., Any]
    if log_dir is None:
        factory = structlog.PrintLoggerFactory(file=sys.stderr)
    else:
        root = logging.getLogger()
        root.handlers = [_file_handler(log_dir), logging.StreamHandler(sys.stderr)]
        for handler in root.handlers:
            handler.setFormatter(_Formatter())
        root.setLevel(level)

        def factory(*_args: object) -> logging.Logger:
            # One name for every line of Scout's, which is how the formatter
            # tells them from a library's.
            return logging.getLogger(LOGGER_NAME)

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            render_exception,
            # Last before rendering: everything added above it is masked too.
            mask_sensitive,
            structlog.dev.ConsoleRenderer(colors=False),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=factory,
        cache_logger_on_first_use=True,
    )


def close_log_file() -> None:
    """Let go of the log file, so that it can be deleted. Nothing more is
    written to it; what is said after this goes to stderr."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        if isinstance(handler, logging.FileHandler):
            root.removeHandler(handler)
            handler.close()


def get_logger(name: str) -> structlog.typing.FilteringBoundLogger:
    """Return a bound logger for a module.

    Args:
        name: Dotted module name, bound as the ``module`` key on every event.
            It is not called ``logger``: that name collides with a keyword
            argument of :func:`structlog.wrap_logger`.
    """
    logger: structlog.typing.FilteringBoundLogger = structlog.get_logger(module=name)
    return logger
