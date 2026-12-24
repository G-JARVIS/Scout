"""The active window's title, and a screenshot of it (T2.11).

Two capabilities that happen to need the same Win32 calls:

- **The title.** `03-command-pipeline.md` §2 puts "the active window title" in
  every prompt. It comes from another application, so it is somebody else's
  text appearing in Scout's prompt -- bounded and labelled, never trusted.
- **The screenshot.** `mss` for the pixels, `GetForegroundWindow` and
  `GetWindowRect` for which rectangle. `F12-explain-screen.md` §4.4: the file
  is written to the cache folder and deleted as soon as the request that
  wanted it is done, and the whole cache is emptied on start.

`mss` is imported inside the method rather than at the top of the file. It
opens a connection to the display when it is constructed, and a core that could
not start on a machine with no display -- a CI runner, a session over SSH --
would be a worse failure than a screenshot that says it did not work.
"""

from __future__ import annotations

import asyncio
import ctypes
import uuid
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal, Protocol, runtime_checkable

from scout.log import get_logger

__all__ = ["MAX_TITLE", "Scope", "ScreenError", "Shot", "WindowsScreen", "Written"]

log = get_logger(__name__)

MAX_TITLE: Final = 120
"""A window title is context, not content.

The same bound `scout.brain.prompt` uses, for the same reason: long enough for
"report-final-v3.docx - Word", short enough that a title somebody has filled
with instructions is truncated rather than read.
"""

Scope = Literal["window", "screen"]


@runtime_checkable
class Written(Protocol):
    """Something with a file on disk. `Shot` is one; so is the SDK's."""

    @property
    def path(self) -> Path: ...


class ScreenError(RuntimeError):
    """The screen could not be read."""


@dataclass(frozen=True, slots=True)
class Shot:
    """One screenshot, on disk in the cache folder."""

    path: Path
    width: int
    height: int
    title: str
    """The active window's title at the moment of capture. Untrusted."""

    scope: Scope

    @property
    def size_kb(self) -> int:
        return max(1, self.path.stat().st_size // 1024) if self.path.exists() else 0


class WindowsScreen:
    """What the `screen.capture` scope reaches.

    Args:
        cache_dir: Where a shot is written. `06-data-model.md` §1 says the
            cache holds "screenshots awaiting a request" and is emptied on
            start, so this is the only place a shot may land -- never the
            data folder, which is backed up and never cleared.
    """

    def __init__(self, cache_dir: Path) -> None:
        self._cache_dir = cache_dir

    async def title(self) -> str:
        """The foreground window's title, bounded. Empty when there is none."""
        return await asyncio.to_thread(self._title)

    async def capture(self, scope: str = "window") -> Shot:
        """Write a PNG of the active window, or of the whole screen.

        `scope` is a plain string rather than `Scope` because the SDK's
        protocol takes one: a plugin passes through whatever the model asked
        for, and the plugin is where an unknown value is turned into a sentence
        the user hears. Anything that is not "window" here is the whole screen.
        """
        return await asyncio.to_thread(self._capture, "window" if scope == "window" else "screen")

    async def discard(self, shot: Written) -> None:
        """Delete a shot. Called as soon as the request that wanted it is done.

        Takes anything with a path rather than this module's `Shot`, because
        the SDK's `Screen` protocol promises to delete any shot and a method
        that only accepted the concrete one would not be that promise.
        """
        await asyncio.to_thread(self._discard, shot.path)

    # The Win32 and mss side

    def _title(self) -> str:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
        user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        user32.GetForegroundWindow.restype = wintypes.HWND

        window = user32.GetForegroundWindow()
        if not window:
            return ""
        length = user32.GetWindowTextLengthW(window)
        if length <= 0:
            return ""
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(window, buffer, length + 1)
        return buffer.value[:MAX_TITLE]

    def _rectangle(self) -> dict[str, int] | None:
        """The foreground window's bounds, or None when there is no window."""
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))

        window = user32.GetForegroundWindow()
        if not window:
            return None
        bounds = wintypes.RECT()
        if not user32.GetWindowRect(window, ctypes.byref(bounds)):
            return None
        width = bounds.right - bounds.left
        height = bounds.bottom - bounds.top
        if width <= 0 or height <= 0:
            # A minimised window has a negative rectangle. Not an error: the
            # caller falls back to the whole screen, having said so.
            return None
        return {"left": bounds.left, "top": bounds.top, "width": width, "height": height}

    def _capture(self, scope: Scope) -> Shot:
        try:
            import mss
            import mss.tools
        except ImportError as error:  # pragma: no cover - mss is a pinned dependency
            raise ScreenError("the screenshot library is not installed") from error

        title = self._title()
        region = self._rectangle() if scope == "window" else None
        asked = scope
        if scope == "window" and region is None:
            log.info("screen.window_unavailable")
            scope = "screen"

        self._cache_dir.mkdir(parents=True, exist_ok=True)
        path = self._cache_dir / f"shot-{uuid.uuid4().hex}.png"
        try:
            with mss.mss() as display:
                area = region if region is not None else display.monitors[1]
                image = display.grab(area)
                mss.tools.to_png(image.rgb, image.size, output=str(path))
        except Exception as error:
            raise ScreenError(f"the screen could not be captured: {error}") from error

        log.info(
            "screen.captured",
            scope=scope,
            asked=asked,
            width=image.size.width,
            height=image.size.height,
        )
        return Shot(
            path=path,
            width=image.size.width,
            height=image.size.height,
            title=title,
            scope=scope,
        )

    @staticmethod
    def _discard(path: Path) -> None:
        path.unlink(missing_ok=True)
        log.info("screen.discarded")
