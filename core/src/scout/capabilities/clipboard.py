"""Reading and writing the Windows clipboard (T2.10).

The Win32 clipboard through `ctypes`, rather than a package, for the same
reason the keyboard capability is: it is thirty lines of API calls, and a
dependency that reaches into every application's copy buffer is a dependency
worth not having.

Two rules this file exists to keep:

**The clipboard is opened for as long as it takes and no longer.** Windows
gives one process at a time exclusive access; a handle left open makes copy and
paste stop working everywhere until Scout exits. Every path closes it,
including the failures.

**Reading is text only.** `CF_UNICODETEXT` and nothing else. A clipboard
holding an image, a file list or an application's private format reads as
empty here rather than as bytes Scout would then have to decide what to do
with. F12 is about explaining text on the screen; an image on the clipboard is
not that.
"""

from __future__ import annotations

import asyncio
import ctypes
import time
from ctypes import wintypes
from typing import Final

from scout.log import get_logger

__all__ = ["MAX_TEXT", "ClipboardError", "WindowsClipboard"]

log = get_logger(__name__)

MAX_TEXT: Final = 100_000
"""How much of the clipboard is read.

A hundred thousand characters is a long document and a short book. Past that
the text is truncated and said to be: a prompt has a token limit anyway, and
reading a gigabyte into memory because somebody copied a log file is a way to
stop the core rather than a feature.
"""

_CF_UNICODETEXT: Final = 13
_GMEM_MOVEABLE: Final = 0x0002
_OPEN_ATTEMPTS: Final = 5
_OPEN_WAIT_S: Final = 0.05


class ClipboardError(RuntimeError):
    """The clipboard could not be read or written."""


def _user32() -> ctypes.WinDLL:
    """user32, with the handle-returning calls declared.

    Without the `restype`, ctypes hands back a C `int` and a 64-bit handle
    arrives with its top half cut off -- which fails as "the clipboard would
    not unlock" rather than as anything that points at the cause.
    """
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetClipboardData.argtypes = (wintypes.UINT,)
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.SetClipboardData.argtypes = (wintypes.UINT, wintypes.HANDLE)
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.IsClipboardFormatAvailable.argtypes = (wintypes.UINT,)
    user32.OpenClipboard.argtypes = (wintypes.HWND,)
    return user32


def _kernel32() -> ctypes.WinDLL:
    """kernel32, likewise: GlobalAlloc and GlobalLock both return handles."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = (wintypes.HGLOBAL,)
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = (wintypes.HGLOBAL,)
    kernel32.GlobalFree.argtypes = (wintypes.HGLOBAL,)
    kernel32.GlobalFree.restype = wintypes.HGLOBAL
    return kernel32


class WindowsClipboard:
    """The clipboard, as the `clipboard.read` and `clipboard.write` scopes see it."""

    async def read(self) -> str:
        """The clipboard's text, or an empty string when it holds no text."""
        return await asyncio.to_thread(self._read)

    async def write(self, text: str) -> None:
        """Replace the clipboard's contents with `text`."""
        await asyncio.to_thread(self._write, text)

    # The Win32 side. Both run in a worker thread: they block.

    def _read(self) -> str:
        user32 = _user32()
        kernel32 = _kernel32()
        self._open(user32)
        try:
            if not user32.IsClipboardFormatAvailable(_CF_UNICODETEXT):
                return ""
            handle = user32.GetClipboardData(_CF_UNICODETEXT)
            if not handle:
                return ""
            pointer = kernel32.GlobalLock(handle)
            if not pointer:
                raise ClipboardError("the clipboard would not unlock")
            try:
                text = ctypes.c_wchar_p(pointer).value or ""
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()

        if len(text) > MAX_TEXT:
            log.info("clipboard.truncated", kept=MAX_TEXT, had=len(text))
            return text[:MAX_TEXT]
        return text

    def _write(self, text: str) -> None:
        user32 = _user32()
        kernel32 = _kernel32()
        size = (len(text) + 1) * ctypes.sizeof(ctypes.c_wchar)
        self._open(user32)
        try:
            user32.EmptyClipboard()
            handle = kernel32.GlobalAlloc(_GMEM_MOVEABLE, size)
            if not handle:
                raise ClipboardError("Windows would not allocate for the clipboard")
            pointer = kernel32.GlobalLock(handle)
            if not pointer:
                raise ClipboardError("the clipboard would not unlock")
            try:
                ctypes.memmove(pointer, ctypes.create_unicode_buffer(text), size)
            finally:
                kernel32.GlobalUnlock(handle)
            # Windows owns the memory once SetClipboardData succeeds, which is
            # why it is not freed here on the happy path.
            if not user32.SetClipboardData(_CF_UNICODETEXT, handle):
                kernel32.GlobalFree(handle)
                raise ClipboardError("Windows refused the clipboard write")
        finally:
            user32.CloseClipboard()

    @staticmethod
    def _open(user32: ctypes.WinDLL) -> None:
        """Take the clipboard, retrying briefly.

        Another application holding it for a moment is ordinary -- every editor
        does it while copying -- so a single failure is not an error worth
        reporting to the user.
        """
        for attempt in range(_OPEN_ATTEMPTS):
            if user32.OpenClipboard(wintypes.HWND(0)):
                return
            if attempt + 1 < _OPEN_ATTEMPTS:
                time.sleep(_OPEN_WAIT_S)
        raise ClipboardError("another application is holding the clipboard")
