"""Entry point for the core service.

It resolves Scout's paths, reads the settings file, starts the event bus,
reports one health line and exits cleanly. From T1.25
the IPC server runs alongside the bus, and the audio, router, brain and guard
modules subscribe to it as each one lands.
"""

from __future__ import annotations

import asyncio
import platform

from scout import __version__
from scout.bus import EventBus
from scout.config import app_paths, load_settings
from scout.log import configure_logging, get_logger

__all__ = ["main", "run"]


async def main() -> int:
    """Start the core, report health, and return a process exit code.

    Returns:
        ``0`` on a clean start and shutdown.
    """
    paths = app_paths()
    paths.create()
    configure_logging(log_dir=paths.logs_dir)
    log = get_logger(__name__)

    settings = load_settings(paths.config_file)

    async with EventBus() as bus:
        log.info(
            "core.health",
            version=__version__,
            python=platform.python_version(),
            status="ok",
            bus=bus.is_running,
            language=settings.language,
            config_present=paths.config_file.is_file(),
        )
    return 0


def run() -> int:
    """Run :func:`main` on a fresh event loop.

    Returns:
        The exit code to hand to the operating system.
    """
    return asyncio.run(main())
