"""Structured logging for the core service.

Two rules from docs/specs/04-security-privacy.md section 7 shape this module:

* INFO and above may carry event names, modules, timings, outcomes, risk tiers
  and confirmation kinds -- never secrets, keys or raw transcripts.
* Transcripts and tool arguments belong at DEBUG, with sensitive fields masked.

Masking itself is T0.13 and is not implemented here.

Log output goes to **stderr**. Standard output is reserved for the IPC port
handshake line described in docs/specs/05-ipc-protocol.md section 2, so nothing
else may be written there.
"""

from __future__ import annotations

import logging
import sys

import structlog

__all__ = ["configure_logging", "get_logger"]


def configure_logging(level: int = logging.INFO, *, force: bool = False) -> None:
    """Configure structlog once for the process.

    Args:
        level: Minimum level to emit. Anything below it is dropped cheaply.
        force: Reconfigure even if structlog is already configured. Left false
            so that a test harness which installed its own processors (for
            example ``structlog.testing.capture_logs``) keeps them.
    """
    if structlog.is_configured() and not force:
        return

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.dev.ConsoleRenderer(colors=False),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stderr),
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
