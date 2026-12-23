"""Entry point for the core service.

It resolves Scout's paths, reads the settings file, starts the event bus and
the IPC server, and then serves the shell until it is asked to stop.

The core is started **by the shell**, as a sidecar, with the IPC token in its
environment (`05-ipc-protocol.md` §2). Started by hand it has no token and
refuses to listen, which is deliberate: a core that accepted connections
without one would be a core any web page could drive. ``--health`` is the way
to check an installation without a shell.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import platform
import signal
from collections.abc import Sequence

from scout import __version__
from scout.bus import EventBus
from scout.config import app_paths, load_settings
from scout.ipc import Frame, IpcServer, TokenMissingError
from scout.ipc.messages import Ping, Pong
from scout.log import configure_logging, get_logger

__all__ = ["main", "run"]

log = get_logger(__name__)


async def main(argv: Sequence[str] | None = None) -> int:
    """Start the core and serve the shell.

    Args:
        argv: Command-line arguments, for tests.

    Returns:
        ``0`` on a clean start and shutdown, ``2`` when there is no token to
        serve with.
    """
    options = _parse(argv)

    paths = app_paths()
    paths.create()
    configure_logging(log_dir=paths.logs_dir)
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
        if options.health:
            return 0

        session = _Session(bus)
        try:
            session.server = IpcServer(session.handle)
        except TokenMissingError as error:
            # Not a crash and not a silent fallback. The shell starts the core;
            # a person running it by hand gets told how to check it instead.
            log.warning("core.no_token", problem=str(error))
            return 2

        await session.server.start()
        try:
            await _until_stopped()
        finally:
            await session.server.stop()
    return 0


class _Session:
    """What the core does with each frame the shell sends.

    One place, so that there is exactly one route from something the shell
    asked for to something the core does. What it must never become is a place
    that acts on a frame before the Guard has seen it: the frames that start
    work (`capture.start`, `confirm.answer`) are wired in with the pipeline
    tasks, and each goes through the Guard on the way.
    """

    def __init__(self, bus: EventBus) -> None:
        self.bus = bus
        self.server: IpcServer | None = None

    async def handle(self, frame: Frame) -> None:
        if isinstance(frame, Ping) and self.server is not None:
            # Liveness, and the one frame that needs nothing from the pipeline.
            await self.server.send(Pong(corr_id=frame.id))
            return
        log.info("ipc.frame", type=getattr(frame, "type", "?"))


async def _until_stopped() -> None:
    """Wait for Ctrl+C, or for the shell to close the process."""
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for name in ("SIGINT", "SIGTERM"):
        if (received := getattr(signal, name, None)) is not None:
            with contextlib.suppress(NotImplementedError, ValueError):
                # Windows has no add_signal_handler for every signal; the
                # KeyboardInterrupt path below covers it.
                loop.add_signal_handler(received, stop.set)
    with contextlib.suppress(KeyboardInterrupt):
        await stop.wait()


def _parse(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="scout", description="Scout's core service")
    parser.add_argument(
        "--health",
        action="store_true",
        help="report one health line and exit, without listening",
    )
    return parser.parse_args(argv)


def run(argv: Sequence[str] | None = None) -> int:
    """Run :func:`main` on a fresh event loop.

    Returns:
        The exit code to hand to the operating system.
    """
    return asyncio.run(main(argv))
