"""The `drafts` plugin: written, shown, delivered -- never sent (T2.14).

`F13-drafts.md`. The acceptance criteria this file covers are named in the
docstrings, because a test that says "AC4" and nothing else is a test nobody
can repair.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from scout.guard import Guard, Outcome, Tier
from scout.plugins import PluginHost
from scout.sdk import Capabilities, WindowChangedError
from scout.store.records import MASK, mask_arguments

PLUGINS = Path(__file__).resolve().parents[2] / "plugins"

MAIL = (
    "Dear Professor Rao,\n\n"
    "I am writing to ask for a week's extension on the assignment.\n\n"
    "Thank you,\nAarav"
)


LINE = "I will be ten minutes late, sorry."
"""A draft that can be typed: nothing in it is a key."""


class FakeClipboard:
    def __init__(self, *, locked: bool = False) -> None:
        self.locked = locked
        self.written: list[str] = []

    async def read(self) -> str:
        return ""

    async def write(self, text: str) -> None:
        if self.locked:
            raise RuntimeError("the clipboard would not unlock")
        self.written.append(text)


class FakeKeyboard:
    def __init__(self, *, elevated: bool = False, limit: int = 5000) -> None:
        self.elevated = elevated
        self.limit = limit
        self.typed: list[str] = []

    async def type_text(self, text: str) -> None:
        if self.elevated:
            raise RuntimeError("that window is running as administrator")
        if len(text) > self.limit:
            raise ValueError(f"{len(text)} characters is more than one passage of dictation")
        self.typed.append(text)


def a_host(
    *, clipboard: FakeClipboard | None = None, keyboard: FakeKeyboard | None = None
) -> PluginHost:
    capabilities: dict[str, Any] = {
        "clipboard": clipboard or FakeClipboard(),
        "keyboard": keyboard or FakeKeyboard(),
    }
    host = PluginHost(Guard(), Capabilities(**capabilities))
    host.load(PLUGINS / "drafts")
    return host


def _params(host: PluginHost) -> dict[str, Any]:
    declared = host.plugins["drafts"].manifest.tool("write_draft")
    assert declared is not None
    return dict(declared.params)


# --- What the tool is declared as -------------------------------------------


@pytest.mark.parametrize("destination", [None, "clipboard", "window"])
def test_a_draft_is_t2_wherever_it_goes(destination: str | None) -> None:
    """F13 §6: T1 for the clipboard and T2 for the window, "the higher of the
    two governs a given call". One declared tier, so it is the higher one."""
    host = a_host()
    arguments: dict[str, Any] = {"text": MAIL}
    if destination is not None:
        arguments["destination"] = destination

    assert host.tool_call("drafts", "write_draft", arguments).tier is Tier.SENSITIVE


def test_the_plugin_claims_no_phrase() -> None:
    """§4.1: the brain writes the draft. A phrase would reach the delivery with
    nothing to deliver, which is why every command in §11 is brain-routed."""
    host = a_host()

    assert [rule for rule in host.rules if rule.plugin == "drafts"] == []


def test_no_tool_here_sends_anything() -> None:
    """AC5, and §6's rule rather than an omission."""
    host = a_host()
    declared = [tool.name for tool in host.plugins["drafts"].manifest.tools]

    assert declared == ["write_draft"]


def test_the_draft_is_marked_so_that_it_is_not_written_down() -> None:
    """§7: a draft is the user's correspondence and the audit row keeps its
    destination and its length. AC3 wants the opposite of the confirmation
    panel, and gets it because the panel is handed the call's own arguments:
    see the manifest, and T2.37."""
    host = a_host()

    assert _params(host)["text"].get("sensitive") is True


def test_the_audit_row_does_not_keep_the_draft() -> None:
    """§7: the log records that a draft was written, its destination and its
    length. The mail itself is the user's correspondence."""
    host = a_host()

    masked = mask_arguments({"text": MAIL, "destination": "clipboard"}, _params(host))

    assert masked == {"text": MASK, "destination": "clipboard"}


# --- The clipboard, which is where a draft goes by default ------------------


@pytest.mark.asyncio
async def test_a_draft_with_nowhere_named_goes_to_the_clipboard() -> None:
    """AC1. §3: "I want the draft on my clipboard when no compose window is
    open, so that nothing is lost." """
    clipboard = FakeClipboard()
    host = a_host(clipboard=clipboard)

    verdict, _ = await host.call("drafts", "write_draft", {"text": MAIL})
    result = await host.call_confirmed(verdict, {"text": MAIL}, kind="click")

    assert result.succeeded
    assert clipboard.written == [MAIL]
    assert "clipboard" in result.message


@pytest.mark.asyncio
async def test_the_reply_says_where_the_draft_went() -> None:
    """§4.2: "The user is told which, every time, in the spoken reply." """
    keyboard = FakeKeyboard()
    host = a_host(keyboard=keyboard)
    arguments = {"text": LINE, "destination": "window"}

    verdict, _ = await host.call("drafts", "write_draft", arguments)
    result = await host.call_confirmed(verdict, arguments, kind="click")

    assert result.succeeded
    assert "window" in result.message
    assert result.data["destination"] == "window"


# --- The window -------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_draft_for_the_window_waits_to_be_allowed() -> None:
    """AC2: Scout offers to type it and waits."""
    keyboard = FakeKeyboard()
    host = a_host(keyboard=keyboard)
    arguments = {"text": MAIL, "destination": "window"}

    verdict, result = await host.call("drafts", "write_draft", arguments)

    assert verdict.outcome is Outcome.NEEDS_CONFIRMATION
    assert result is None or not result.succeeded
    assert keyboard.typed == [], "nothing is typed before the user says so"


@pytest.mark.asyncio
async def test_a_draft_nobody_allowed_changes_nothing() -> None:
    """AC4: when the user refuses, nothing is typed and the clipboard is
    unchanged. Refusing is not answering, so nothing follows the verdict."""
    clipboard = FakeClipboard()
    keyboard = FakeKeyboard()
    host = a_host(clipboard=clipboard, keyboard=keyboard)

    await host.call("drafts", "write_draft", {"text": MAIL, "destination": "window"})

    assert keyboard.typed == []
    assert clipboard.written == []


@pytest.mark.asyncio
@pytest.mark.parametrize("ending", ["\n", "\r\n", "\t", "\n\n", " \n"])
async def test_a_draft_does_not_submit_itself(ending: str) -> None:
    """AC6 and §6: typed text is never followed by Enter or Tab."""
    keyboard = FakeKeyboard()
    host = a_host(keyboard=keyboard)
    arguments = {"text": LINE + ending, "destination": "window"}

    verdict, _ = await host.call("drafts", "write_draft", arguments)
    result = await host.call_confirmed(verdict, arguments, kind="click")

    assert result.succeeded
    assert keyboard.typed == [LINE]


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ["\n", "\r\n", "\t", "\x1b", "\u2028"])
async def test_a_draft_that_would_press_a_key_goes_to_the_clipboard(key: str) -> None:
    """§4.3. A line break inside a draft is the mail's own, so it is kept; but
    typed, it is the Enter key, which sends a chat message or runs a command.
    Pasted, it is a line break."""
    clipboard, keyboard = FakeClipboard(), FakeKeyboard()
    host = a_host(clipboard=clipboard, keyboard=keyboard)
    arguments = {"text": f"hello{key}world", "destination": "window"}

    verdict, _ = await host.call("drafts", "write_draft", arguments)
    result = await host.call_confirmed(verdict, arguments, kind="click")

    assert result.succeeded
    assert keyboard.typed == []
    assert clipboard.written == [f"hello{key}world"]
    assert result.data["destination"] == "clipboard"
    assert "clipboard" in result.message, "and the user is told where it went"


# --- Only the window the user was asked about -------------------------------


class AimedKeyboard(FakeKeyboard):
    """A keyboard that knows which window is in front, as the real one does."""

    def __init__(self, front: int) -> None:
        super().__init__()
        self.now = front
        self.into: list[int] = []

    async def front(self) -> int:
        return self.now

    async def type_into(self, window: int, text: str) -> None:
        if window != self.now:
            raise WindowChangedError
        self.into.append(window)
        self.typed.append(text)


@pytest.mark.asyncio
async def test_a_draft_goes_into_the_window_that_was_in_front_when_asked() -> None:
    keyboard = AimedKeyboard(front=7)
    host = a_host(keyboard=keyboard)
    arguments = {"text": LINE, "destination": "window"}

    verdict, _ = await host.call("drafts", "write_draft", arguments)
    result = await host.call_confirmed(verdict, arguments, kind="click")

    assert result.succeeded
    assert keyboard.into == [7]
    assert keyboard.typed == [LINE]


@pytest.mark.asyncio
async def test_a_draft_is_not_typed_into_some_other_window() -> None:
    """The user agreed to it going into the window they were looking at. It is
    not lost either: §3 wants a draft with nowhere to go on the clipboard."""
    clipboard, keyboard = FakeClipboard(), AimedKeyboard(front=7)
    host = a_host(clipboard=clipboard, keyboard=keyboard)
    arguments = {"text": LINE, "destination": "window"}

    verdict, _ = await host.call("drafts", "write_draft", arguments)
    keyboard.now = 8
    result = await host.call_confirmed(verdict, arguments, kind="click")

    assert keyboard.typed == []
    assert clipboard.written == [LINE]
    assert result.succeeded
    assert result.data["destination"] == "clipboard"
    assert "window" in result.message
    assert "clipboard" in result.message


@pytest.mark.asyncio
async def test_an_elevated_window_is_reported_not_worked_around() -> None:
    """Windows refuses input to an elevated window from a normal process, and
    `04-security-privacy.md` says Scout never asks to be elevated."""
    host = a_host(keyboard=FakeKeyboard(elevated=True))
    arguments = {"text": LINE, "destination": "window"}

    verdict, _ = await host.call("drafts", "write_draft", arguments)
    result = await host.call_confirmed(verdict, arguments, kind="click")

    assert not result.succeeded
    assert result.code == "admin_window_blocked"


@pytest.mark.asyncio
async def test_a_draft_longer_than_one_passage_says_so() -> None:
    """The schema stops this first; the capability's own limit is the second
    line, and a tool that let a `ValueError` out would read as a crash."""
    host = a_host(keyboard=FakeKeyboard(limit=10))
    arguments = {"text": LINE, "destination": "window"}

    verdict, _ = await host.call("drafts", "write_draft", arguments)
    result = await host.call_confirmed(verdict, arguments, kind="click")

    assert not result.succeeded
    assert result.code == "too_long"


# --- Nothing to deliver, and nowhere to put it ------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["", "   ", "\n\n", "\t"])
async def test_a_draft_that_is_only_whitespace_says_so(text: str) -> None:
    host = a_host()
    arguments = {"text": text}

    verdict, _ = await host.call("drafts", "write_draft", arguments)
    result = await host.call_confirmed(verdict, arguments, kind="click")

    assert not result.succeeded
    assert result.code == "empty"


@pytest.mark.asyncio
async def test_a_clipboard_that_will_not_unlock_says_so() -> None:
    host = a_host(clipboard=FakeClipboard(locked=True))
    arguments = {"text": MAIL}

    verdict, _ = await host.call("drafts", "write_draft", arguments)
    result = await host.call_confirmed(verdict, arguments, kind="click")

    assert not result.succeeded
    assert result.code == "clipboard_error"


@pytest.mark.asyncio
async def test_a_destination_nobody_declared_never_reaches_the_tool() -> None:
    """ "Reject, never coerce": the enum is checked before the call, so a
    destination the model invented is refused rather than read as `clipboard`."""
    clipboard = FakeClipboard()
    host = a_host(clipboard=clipboard)

    verdict, _ = await host.call("drafts", "write_draft", {"text": MAIL, "destination": "outbox"})

    assert verdict.outcome is Outcome.REFUSED
    assert clipboard.written == []


# --- What is said about a draft afterwards ----------------------------------


@pytest.mark.asyncio
async def test_nothing_of_the_draft_is_in_the_result() -> None:
    """AC7 and §7: the reply and the result's data carry the destination and
    the length. INFO is built from the data, which is why it is checked here."""
    host = a_host()
    arguments = {"text": MAIL}

    verdict, _ = await host.call("drafts", "write_draft", arguments)
    result = await host.call_confirmed(verdict, arguments, kind="click")

    assert "extension" not in result.message
    assert "Rao" not in result.message
    assert set(result.data) == {"destination", "characters"}
    assert result.data["characters"] == len(MAIL)
    assert "extension" not in str(result.as_log_fields())
