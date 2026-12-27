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

import asyncio
import json
import os
import re
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from scout.ipc import server as server_module
from scout.ipc.messages import Hello, HelloPayload
from scout.ipc.server import (
    DEV_SERVER_ORIGIN,
    MAX_WAITING,
    MIN_TOKEN_LENGTH,
    SHELL_ORIGIN,
    TOKEN_VARIABLE,
    IpcServer,
    TokenMissingError,
    allowed_origins,
)

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "core" / "src" / "scout"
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


@pytest.mark.parametrize(
    "origin",
    [
        "null",
        "http://localhost",
        "http://127.0.0.1",
        "http://localhost:14200",
        "https://tauri.localhost",
        "http://tauri.localhost:8080",
        "http://evil.localhost",
        "http://tauri.localhost.evil.test",
        "http://tauri.localhost, https://example.com",
    ],
)
async def test_nor_is_anything_that_only_resembles_the_shell(address: str, origin: str) -> None:
    """Compared whole. A prefix, a suffix or a wildcard would let one in."""
    with pytest.raises(InvalidStatus) as refused:
        async with connect(address, additional_headers={"Origin": origin}):
            pass

    assert refused.value.response.status_code == 403


def test_an_installed_core_allows_the_shell_s_origin_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The development server is a developer's; no user has one."""
    monkeypatch.setattr(sys, "frozen", True, raising=False)

    assert allowed_origins() == {"http://tauri.localhost"}


def test_a_checkout_allows_the_development_server_as_well() -> None:
    assert allowed_origins() == {SHELL_ORIGIN, DEV_SERVER_ORIGIN}


def test_the_origins_are_the_ones_the_shell_is_configured_with() -> None:
    """Both come from `tauri.conf.json`: the port of its development server, and
    a scheme that is `http` for as long as no window asks for the other one."""
    conf = json.loads(
        (ROOT / "desktop" / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8")
    )

    assert conf["build"]["devUrl"] == DEV_SERVER_ORIGIN
    assert not any(window.get("useHttpsScheme") for window in conf["app"]["windows"])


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


def test_the_token_does_not_stay_where_a_program_scout_starts_can_read_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A child process is given a copy of the environment, and Scout starts
    whatever application the user names."""
    monkeypatch.setenv(TOKEN_VARIABLE, TOKEN)

    IpcServer(_nothing)

    # Asked for by name: a failure that printed the environment would print secrets.
    assert os.environ.get(TOKEN_VARIABLE) is None


async def test_only_so_many_may_wait_at_the_door(address: str) -> None:
    """A connection that never says hello costs memory until it is timed out."""
    waiting = [await connect(address) for _ in range(MAX_WAITING)]
    try:
        async with connect(address) as one_too_many:
            with pytest.raises(ConnectionClosed):
                await asyncio.wait_for(one_too_many.recv(), timeout=1)
    finally:
        for socket in waiting:
            await socket.close()


async def test_two_that_arrive_together_are_not_both_let_in(address: str) -> None:
    """Both know the token and both were waiting: still one client."""
    hello = Hello(payload=HelloPayload(token=TOKEN, client="desktop-shell", client_version="0"))
    async with connect(address) as first, connect(address) as second:
        await asyncio.gather(*(c.send(hello.model_dump_json()) for c in (first, second)))
        answers = await asyncio.gather(
            *(asyncio.wait_for(c.recv(), timeout=2) for c in (first, second)),
            return_exceptions=True,
        )

    assert sum(isinstance(answer, str) for answer in answers) == 1
