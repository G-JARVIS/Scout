"""Which window text is typed into, and what may be typed (T2.74).

The Win32 calls are behind `Desk`, so none of this touches the computer.
"""

from __future__ import annotations

import pytest

from scout.capabilities.keyboard import WindowsKeyboard
from scout.sdk import AimedKeyboard, WindowChangedError

MAIL = 7
NOTES = 8
SCOUT = 99


class FakeDesk:
    """Three windows, one of them Scout's own."""

    def __init__(self, front: int, *, lets_go: bool = True, after: int = 1) -> None:
        self.now = front
        self.lets_go = lets_go
        self.after = after
        self.typed: list[tuple[int, str]] = []
        self.raised: list[int] = []

    def front(self) -> int:
        return self.now

    def is_scout(self, window: int) -> bool:
        return window == SCOUT

    def bring_forward(self, window: int) -> None:
        self.raised.append(window)
        if self.lets_go and len(self.raised) >= self.after:
            self.now = window

    def send(self, text: str) -> None:
        self.typed.append((self.now, text))


def test_the_real_keyboard_can_be_aimed() -> None:
    """The host asks for this by shape, so a method renamed here would quietly
    turn the check off."""
    assert isinstance(WindowsKeyboard(), AimedKeyboard)


async def test_it_types_into_the_window_that_is_still_in_front() -> None:
    desk = FakeDesk(MAIL)
    await WindowsKeyboard(desk).type_into(MAIL, "hello")
    assert desk.typed == [(MAIL, "hello")]
    assert desk.raised == []


async def test_the_click_on_scouts_own_panel_does_not_count_as_leaving() -> None:
    """Agreeing is a click in Scout's window, which puts Scout in front."""
    desk = FakeDesk(SCOUT)
    await WindowsKeyboard(desk).type_into(MAIL, "hello")
    assert desk.typed == [(MAIL, "hello")]


async def test_it_asks_again_when_the_window_does_not_come_at_once() -> None:
    """The shell hands over the right to bring a window forward as the answer is
    sent, so the core can be the first of the two to get there."""
    desk = FakeDesk(SCOUT, after=3)
    await WindowsKeyboard(desk).type_into(MAIL, "hello")
    assert desk.typed == [(MAIL, "hello")]


async def test_it_does_not_pull_the_user_back_from_another_window() -> None:
    desk = FakeDesk(NOTES)
    with pytest.raises(WindowChangedError):
        await WindowsKeyboard(desk).type_into(MAIL, "hello")
    assert desk.typed == []
    assert desk.raised == []


async def test_a_window_that_will_not_come_back_gets_nothing() -> None:
    """Closed, or Windows did not allow it. Typing would go into Scout."""
    desk = FakeDesk(SCOUT, lets_go=False)
    with pytest.raises(WindowChangedError):
        await WindowsKeyboard(desk).type_into(MAIL, "hello")
    assert desk.typed == []


@pytest.mark.parametrize("front", [0, SCOUT])
async def test_there_may_be_no_window_to_type_into(front: int) -> None:
    """Nothing in front, or the request was typed into Scout itself."""
    desk = FakeDesk(front)
    keyboard = WindowsKeyboard(desk)
    assert await keyboard.front() == 0
    with pytest.raises(WindowChangedError):
        await keyboard.type_into(0, "hello")
    assert desk.typed == []


@pytest.mark.parametrize("key", ["\n", "\r", "\t", "\x08", "\x1b", "\u2028", "\u2029"])
async def test_no_text_can_press_a_key(key: str) -> None:
    """F5 §6 and F13 §6, once more at the bottom, whatever asked for it."""
    desk = FakeDesk(MAIL)
    with pytest.raises(ValueError, match="key"):
        await WindowsKeyboard(desk).type_text(f"hello{key}world")
    assert desk.typed == []


async def test_any_ordinary_character_is_typed() -> None:
    desk = FakeDesk(MAIL)
    text = "नमस्ते — see you at 5\u00a0pm 👋🏽"
    await WindowsKeyboard(desk).type_text(text)
    assert desk.typed == [(MAIL, text)]
