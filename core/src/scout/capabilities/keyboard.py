"""Typing text into whatever window has focus (T1.24).

`F5-talk-to-type.md` is the feature; this is the one way Scout puts characters
into another application. `SendInput` with `KEYEVENTF_UNICODE` rather than
per-key virtual codes, because the text may be any character at all — a name,
a Hindi word, an em dash — and a virtual-key mapping would be a keyboard-layout
bug waiting to happen.

Nothing here interprets the text. There is no key-combination syntax, no
escape sequence, no way to express Ctrl+C: the only thing this can do is type
characters, which means a transcript that happens to read "press alt f4"
inserts those words rather than doing it. A line break or a tab is a key and
not a character, so text that holds one is refused (T2.74).
"""

from __future__ import annotations

import asyncio
import ctypes
import os
import time
from ctypes import wintypes
from typing import Final, Protocol

from scout.capabilities.cleanup import presses_a_key
from scout.log import get_logger
from scout.sdk import WindowChangedError

__all__ = ["MAX_TEXT", "Desk", "WindowsKeyboard"]

log = get_logger(__name__)

MAX_TEXT: Final = 5000
"""One dictated passage. The 30 s capture limit makes anything longer
impossible to have said, and a bound here is what keeps a loop from typing
forever into someone's document.
"""

_LOOKS: Final = 25
_BETWEEN_LOOKS: Final = 0.02
"""Half a second for a window to come back to the front."""

_INPUT_KEYBOARD: Final = 1
_KEYEVENTF_KEYUP: Final = 0x0002
_KEYEVENTF_UNICODE: Final = 0x0004


class _KeyboardInput(ctypes.Structure):
    _fields_ = (
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
    )


class _InputUnion(ctypes.Union):
    _fields_ = (("ki", _KeyboardInput),)


class _Input(ctypes.Structure):
    _fields_ = (
        ("type", wintypes.DWORD),
        ("union", _InputUnion),
    )


def _events_for(character: str) -> list[_Input]:
    """A key down and a key up for one character, as a Unicode scan code."""
    events: list[_Input] = []
    for flags in (_KEYEVENTF_UNICODE, _KEYEVENTF_UNICODE | _KEYEVENTF_KEYUP):
        event = _Input(
            type=_INPUT_KEYBOARD,
            union=_InputUnion(
                ki=_KeyboardInput(
                    wVk=0,
                    wScan=ord(character),
                    dwFlags=flags,
                    time=0,
                    dwExtraInfo=None,
                )
            ),
        )
        events.append(event)
    return events


class Desk(Protocol):
    """The four things this module asks of Windows."""

    def front(self) -> int: ...
    def is_scout(self, window: int) -> bool: ...
    def bring_forward(self, window: int) -> None: ...
    def send(self, text: str) -> None: ...


class _WindowsDesk:
    """`Desk`, on user32."""

    def front(self) -> int:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetForegroundWindow.restype = wintypes.HWND
        return int(user32.GetForegroundWindow() or 0)

    def is_scout(self, window: int) -> bool:
        """Whether this is the shell's window. The shell starts the core, so it
        is the one that belongs to this process's parent."""
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(window, ctypes.byref(owner))
        return owner.value in (os.getpid(), os.getppid())

    def bring_forward(self, window: int) -> None:
        """Ask for it. Windows ignores this unless the program in front allows it,
        which the shell does when a question is answered (`window.rs`). So the
        caller looks afterwards."""
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
        user32.SetForegroundWindow(window)

    def send(self, text: str) -> None:
        # Characters outside the basic plane are two UTF-16 units, and
        # SendInput takes one unit per event, so the text is encoded first
        # and sent unit by unit. Without this an emoji types as one wrong
        # character.
        units = text.encode("utf-16-le")
        events: list[_Input] = []
        for index in range(0, len(units), 2):
            unit = int.from_bytes(units[index : index + 2], "little")
            events.extend(_events_for(chr(unit)))

        array = (_Input * len(events))(*events)
        sent = ctypes.windll.user32.SendInput(len(events), array, ctypes.sizeof(_Input))
        if sent != len(events):
            raise RuntimeError(
                "Windows accepted only part of the text; "
                "the focused window may be running as administrator"
            )


class WindowsKeyboard:
    """The `keyboard` capability: type text into the focused window."""

    def __init__(self, desk: Desk | None = None) -> None:
        self._desk = desk if desk is not None else _WindowsDesk()

    async def type_text(self, text: str) -> None:
        """Type `text` wherever the cursor is.

        Raises:
            ValueError: The text is longer than one dictated passage can be, or
                holds something that is a key and not a character.
        """
        if self._checked(text):
            await asyncio.to_thread(self._desk.send, text)
            self._typed(text)

    async def front(self) -> int:
        """The window in front, or 0 if there is none to type into. Scout's own
        does not count: a draft is for somewhere else."""

        def look() -> int:
            window = self._desk.front()
            return 0 if not window or self._desk.is_scout(window) else window

        return await asyncio.to_thread(look)

    async def type_into(self, window: int, text: str) -> None:
        """Type `text` into this window, and into no other.

        If the user has gone to another window, that is where they are now and
        nothing is typed. Scout's own window is the exception: answering the
        question was a click in it, so the one they came from is brought back.

        Raises:
            ValueError: As `type_text`.
            WindowChangedError: That window is not in front.
        """
        if not self._checked(text):
            return
        if not window:
            raise WindowChangedError
        if await asyncio.to_thread(self._returned_to, window):
            await asyncio.to_thread(self._type_if_front, window, text)
            self._typed(text)
            return
        raise WindowChangedError

    def _returned_to(self, window: int) -> bool:
        front = self._desk.front()
        if front and self._desk.is_scout(front):
            for _ in range(_LOOKS):
                # Again each time, because the shell's leave to do it may still be on
                # its way. Only from Scout: anywhere else is where the user went.
                if front and self._desk.is_scout(front):
                    self._desk.bring_forward(window)
                front = self._desk.front()
                if front == window or (front and not self._desk.is_scout(front)):
                    break
                time.sleep(_BETWEEN_LOOKS)
        return self._desk.front() == window

    def _type_if_front(self, window: int, text: str) -> None:
        """Looked at once more, with nothing between the look and the typing."""
        if self._desk.front() != window:
            raise WindowChangedError
        self._desk.send(text)

    @staticmethod
    def _checked(text: str) -> bool:
        if len(text) > MAX_TEXT:
            raise ValueError(f"{len(text)} characters is more than one passage of dictation")
        if presses_a_key(text):
            raise ValueError("That text holds a line break or another key, not only characters")
        return bool(text)

    @staticmethod
    def _typed(text: str) -> None:
        # The length, never the text: this is dictation, so the text is
        # whatever the user was writing (`04-security-privacy.md` §7).
        log.info("keyboard.typed", characters=len(text))
