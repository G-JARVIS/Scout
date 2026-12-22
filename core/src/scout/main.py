"""Entry point for the core service.

For now it starts, reports one health line and exits cleanly. The event bus
(T0.10) starts here, and from T1.25 the IPC server runs alongside it.
"""

from __future__ import annotations

import asyncio
import platform

from scout import __version__
from scout.log import configure_logging, get_logger

__all__ = ["main", "run"]


async def main() -> int:
    """Start the core, report health, and return a process exit code.

    Returns:
        ``0`` on a clean start and shutdown.
    """
    configure_logging()
    log = get_logger(__name__)
    log.info(
        "core.health",
        version=__version__,
        python=platform.python_version(),
        status="ok",
    )
    return 0


def run() -> int:
    """Run :func:`main` on a fresh event loop.

    Returns:
        The exit code to hand to the operating system.
    """
    return asyncio.run(main())
