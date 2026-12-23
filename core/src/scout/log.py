"""Structured logging for the core service (T0.13).

`04-security-privacy.md` §7 is a table of three rows, and this module is those
three rows in code:

| Level | May contain |
| --- | --- |
| INFO and above | Event names, module, timings, outcome, risk tier, confirmation kind |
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
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final

import structlog
from structlog.typing import EventDict, WrappedLogger

__all__ = [
    "REDACTED",
    "configure_logging",
    "get_logger",
    "mask_sensitive",
]

REDACTED: Final = "[redacted]"
_TRUNCATED: Final = "[dropped at this level]"
LOG_RETENTION_DAYS: Final = 14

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


def _mask_value(value: object, *, depth: int = 0) -> object:
    if depth >= _MAX_DEPTH:
        return REDACTED
    if isinstance(value, str):
        return _scrub_text(value)
    if isinstance(value, dict):
        return {
            str(key): (REDACTED if _is_secret_key(str(key)) else _mask_value(item, depth=depth + 1))
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple, set)):
        return [_mask_value(item, depth=depth + 1) for item in value]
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
        elif key in CONTENT_KEYS and not is_debug:
            event_dict[key] = _TRUNCATED
        else:
            event_dict[key] = _mask_value(event_dict[key])

    return event_dict


def _file_handler(directory: Path) -> logging.Handler:
    """A daily log file, kept for the retention `04-security-privacy.md` sets."""
    directory.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.TimedRotatingFileHandler(
        directory / "scout.log",
        when="midnight",
        backupCount=LOG_RETENTION_DAYS,
        encoding="utf-8",
        delay=True,
    )
    handler.setFormatter(logging.Formatter("%(message)s"))
    return handler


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
            handler.setFormatter(logging.Formatter("%(message)s"))
        root.setLevel(level)
        factory = structlog.stdlib.LoggerFactory()

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            # Last before rendering: everything added above it is masked too.
            mask_sensitive,
            structlog.dev.ConsoleRenderer(colors=False),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=factory,
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> structlog.typing.FilteringBoundLogger:
    """Return a bound logger for a module.

    Args:
        name: Dotted module name, bound as the ``module`` key on every event.
            It is not called ``logger``: that name collides with a keyword
            argument of :func:`structlog.wrap_logger`.
    """
    logger: structlog.typing.FilteringBoundLogger = structlog.get_logger(module=name)
    return logger
