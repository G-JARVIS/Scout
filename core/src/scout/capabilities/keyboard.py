"""Typing text into whatever window has focus (T1.24).

`F5-talk-to-type.md` is the feature; this is the one way Scout puts characters
into another application. `SendInput` with `KEYEVENTF_UNICODE` rather than
per-key virtual codes, because the text may be any character at all — a name,
a Hindi word, an em dash — and a virtual-key mapping would be a keyboard-layout
bug waiting to happen.

Nothing here interprets the text. There is no key-combination syntax, no
escape sequence, no way to express Ctrl+C: the only thing this can do is type
characters, which means a transcript that happens to read "press alt f4"
inserts those words rather than doing it.
"""

from __future__ import annotations

import asyncio
import ctypes
from ctypes import wintypes
from typing import Final

from scout.log import get_logger

__all__ = ["MAX_TEXT", "WindowsKeyboard"]

log = get_logger(__name__)

MAX_TEXT: Final = 5000
"""One dictated passage. The 30 s capture limit makes anything longer
impossible to have said, and a bound here is what keeps a loop from typing
forever into someone's document.
"""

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


class WindowsKeyboard:
    """The `keyboard` capability: type text into the focused window."""

    async def type_text(self, text: str) -> None:
        """Type `text` wherever the cursor is.

        Raises:
            ValueError: The text is longer than one dictated passage can be.
        """
        if len(text) > MAX_TEXT:
            raise ValueError(f"{len(text)} characters is more than one passage of dictation")
        if not text:
            return

        def send() -> None:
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

        await asyncio.to_thread(send)
        # The length, never the text: this is dictation, so the text is
        # whatever the user was writing (`04-security-privacy.md` §7).
        log.info("keyboard.typed", characters=len(text))
