"""Local connection hijack (`04-security-privacy.md` §3).

> A malicious website talks to the core -- localhost only, secret token, origin
> check.

`tests/integration/test_ipc_server.py` already drives every rule of the
handshake against a real socket, and this file does not repeat it. What it adds
is the part that cannot be tested one connection at a time: that nothing in the
core has since widened the bind address, that the token is required to exist
rather than merely compared, and -- in one test, because it is the threat in a
sentence -- that something identifying itself as a web page is refused before a
frame is read.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from scout.ipc import server as server_module
from scout.ipc.server import ALLOWED_ORIGIN, MIN_TOKEN_LENGTH, IpcServer, TokenMissingError

CORE = Path(__file__).resolve().parents[2] / "core" / "src" / "scout"
TOKEN = "c" * 64


@pytest.fixture
async def address() -> AsyncIterator[str]:
    frames: list[object] = []

    async def collect(frame: object) -> None:
        frames.append(frame)

    ipc = IpcServer(collect, token=TOKEN)
    await ipc.start(announce=False)
    yield f"ws://127.0.0.1:{ipc.port}/ipc"
    await ipc.stop()


async def test_a_web_page_is_turned_away_at_the_door(address: str) -> None:
    """The threat itself: a page on the user's own browser, with the user's own
    session, opening a socket to a port it guessed."""
    with pytest.raises(InvalidStatus):
        async with connect(address, additional_headers={"Origin": "https://example.com"}):
            pass


async def test_so_is_a_page_served_from_localhost(address: str) -> None:
    """A development server on the same machine is still not the shell.

    Worth its own test because "localhost only" sounds like it covers this and
    does not: a page at `http://localhost:5173` is as much a web page as any
    other, and the origin is what tells them apart.
    """
    with pytest.raises(InvalidStatus):
        async with connect(address, additional_headers={"Origin": "http://localhost:5173"}):
            pass


def test_the_origin_that_is_allowed_is_the_shell_s_own() -> None:
    """`tauri://localhost` is a scheme no web page can claim."""
    assert ALLOWED_ORIGIN == "tauri://localhost"
    assert not ALLOWED_ORIGIN.startswith(("http://", "https://"))


def test_a_core_with_no_token_refuses_to_start() -> None:
    """Not "accepts everything": refuses. A core with no token is a core any
    page can drive, so there is no such core."""
    with pytest.raises(TokenMissingError):
        IpcServer(_nothing, token="")


def test_a_short_token_is_not_a_token() -> None:
    with pytest.raises(TokenMissingError):
        IpcServer(_nothing, token="a" * (MIN_TOKEN_LENGTH - 1))


def test_nothing_in_the_core_listens_beyond_this_machine() -> None:
    """One grep, and the reason it is worth running every time.

    A bind address is a single string, changed by one person in one line, and
    the difference between "the user's laptop" and "the user's coffee shop" is
    that string. The same goes for a provider base URL pointed at a loopback
    address by mistake -- hence the whole package rather than the server.
    """
    offending: list[str] = []
    for path in sorted(CORE.rglob("*.py")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if re.search(r"0\.0\.0\.0|\[::\]|\"\"\s*,\s*#\s*bind", line):
                offending.append(f"{path.name}:{number}")

    assert not offending, f"these bind beyond the loopback: {offending}"


def test_the_server_binds_the_loopback_by_default() -> None:
    source = Path(server_module.__file__).read_text(encoding="utf-8")

    assert 'host: str = "127.0.0.1"' in source


async def _nothing(frame: object) -> None:
    return None
