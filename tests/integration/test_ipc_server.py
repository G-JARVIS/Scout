"""Tests for the IPC server handshake (T1.25).

Every rule in `05-ipc-protocol.md` §2 has a test here, and most of them are
about refusing something. `04-security-privacy.md` §3 names the threat: a
malicious web page can open a WebSocket to localhost, so this is the one
interface on the machine that something other than Scout can reach. The random
port is not the protection; the token is.

These run a real server on a real loopback socket and connect a real client,
because the handshake is exactly where a mocked test would prove nothing: the
`Origin` check happens in the HTTP upgrade, before any frame exists.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

import pytest
import websockets
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from scout.bus import EventBus
from scout.ipc import Frame
from scout.ipc.messages import Hello, HelloPayload, Ping, StateChanged, StateChangedPayload
from scout.ipc.protocol import CloseCode
from scout.ipc.server import (
    DEV_SERVER_ORIGIN,
    HANDSHAKE_SECONDS,
    SHELL_ORIGIN,
    IpcServer,
    TokenMissingError,
)

TOKEN = "a" * 64
OTHER_TOKEN = "b" * 64


class Collector:
    """Somewhere for the frames the server accepts to land."""

    def __init__(self) -> None:
        self.frames: list[Frame] = []

    async def __call__(self, frame: Frame) -> None:
        self.frames.append(frame)


@pytest.fixture
async def server() -> AsyncIterator[tuple[IpcServer, Collector, str]]:
    collector = Collector()
    ipc = IpcServer(collector, token=TOKEN)
    await ipc.start(announce=False)
    yield ipc, collector, f"ws://127.0.0.1:{ipc.port}/ipc"
    await ipc.stop()


def hello(token: str = TOKEN, *, protocol: str = "1.0") -> str:
    return Hello(
        protocol=protocol,
        payload=HelloPayload(token=token, client="desktop-shell", client_version="0.1.0"),
    ).model_dump_json()


async def closed_code(url: str, frame: str | None, **kwargs: object) -> int:
    """Connect, optionally send a frame, and return the close code."""
    async with connect(url, **kwargs) as client:  # type: ignore[arg-type]
        try:
            # The send is inside the try as well: a rejection the server makes
            # up front — a second client — closes the socket before anything
            # can be sent, and that is a pass, not an error.
            if frame is not None:
                await client.send(frame)
            await asyncio.wait_for(client.recv(), timeout=HANDSHAKE_SECONDS + 3)
        except ConnectionClosed as closed:
            return int(closed.rcvd.code) if closed.rcvd else 0
        except TimeoutError:
            return 0
    return 0


# The handshake as the spec writes it


async def test_the_shell_connects_and_gets_hello_ok(
    server: tuple[IpcServer, Collector, str],
) -> None:
    _, _, url = server

    async with connect(url) as client:
        await client.send(hello())
        reply = json.loads(await client.recv())

    assert reply["type"] == "hello.ok"
    assert reply["payload"]["state"] == "idle"


async def test_hello_ok_answers_the_hello_it_replies_to(
    server: tuple[IpcServer, Collector, str],
) -> None:
    """`05-ipc-protocol.md` §3: a reply carries the request's id in `corr_id`,
    which is what lets the shell match a reply to what it asked."""
    _, _, url = server
    sent = Hello(payload=HelloPayload(token=TOKEN, client="desktop-shell", client_version="0.1.0"))

    async with connect(url) as client:
        await client.send(sent.model_dump_json())
        reply = json.loads(await client.recv())

    assert reply["corr_id"] == str(sent.id)


async def test_frames_after_the_handshake_reach_the_core(
    server: tuple[IpcServer, Collector, str],
) -> None:
    _, collector, url = server

    async with connect(url) as client:
        await client.send(hello())
        await client.recv()
        await client.send(Ping().model_dump_json())
        await asyncio.sleep(0.1)

    assert [type(frame).__name__ for frame in collector.frames] == ["Hello", "Ping"]


async def test_the_hello_reaches_the_core_once_it_is_accepted() -> None:
    """The handshake is the server's, but connecting is news the core acts on:
    the briefing and the setup status both wait for it.

    Handed on after `hello.ok` and with the connection open, so what the core
    sends in answer has somewhere to go, and in the order the shell expects.
    """
    seen: list[Frame] = []

    async def answer(frame: Frame) -> None:
        seen.append(frame)
        await ipc.send(
            StateChanged(payload=StateChangedPayload(state="listening", session_id=None))
        )

    ipc = IpcServer(answer, token=TOKEN)
    await ipc.start(announce=False)
    try:
        async with connect(f"ws://127.0.0.1:{ipc.port}/ipc") as client:
            await client.send(hello())
            replies = [
                json.loads(await asyncio.wait_for(client.recv(), timeout=5))["type"]
                for _ in range(2)
            ]
    finally:
        await ipc.stop()

    assert replies == ["hello.ok", "state.changed"]
    assert [type(frame).__name__ for frame in seen] == ["Hello"]


async def test_a_refused_hello_does_not_reach_the_core(
    server: tuple[IpcServer, Collector, str],
) -> None:
    _, collector, url = server

    await closed_code(url, hello(OTHER_TOKEN))

    assert collector.frames == []


async def test_the_core_can_send_a_frame_to_the_shell(
    server: tuple[IpcServer, Collector, str],
) -> None:
    ipc, _, url = server

    async with connect(url) as client:
        await client.send(hello())
        await client.recv()
        await ipc.send(
            StateChanged(payload=StateChangedPayload(state="listening", session_id=None))
        )
        pushed = json.loads(await client.recv())

    assert pushed["type"] == "state.changed"
    assert pushed["payload"]["state"] == "listening"


# What is refused


async def test_a_wrong_token_is_closed_with_4401(
    server: tuple[IpcServer, Collector, str],
) -> None:
    _, _, url = server

    assert await closed_code(url, hello(OTHER_TOKEN)) == CloseCode.BAD_TOKEN


async def test_a_rejected_client_is_not_told_why(
    server: tuple[IpcServer, Collector, str],
) -> None:
    """A server that distinguishes "wrong token" from "too late" answers
    questions for whoever is asking."""
    _, _, url = server

    async with connect(url) as client:
        await client.send(hello(OTHER_TOKEN))
        with pytest.raises(ConnectionClosed) as closed:
            await client.recv()

    assert closed.value.rcvd is not None
    assert closed.value.rcvd.reason == ""


async def test_a_frame_that_is_not_hello_cannot_come_first(
    server: tuple[IpcServer, Collector, str],
) -> None:
    """§2 step 5: "Nothing else is accepted first." A `cancel` sent before the
    handshake would otherwise be acted on by a core that has not checked who
    is asking."""
    _, collector, url = server

    code = await closed_code(url, Ping().model_dump_json())

    assert code == CloseCode.BAD_TOKEN
    assert collector.frames == [], "nothing before the handshake reaches the core"


async def test_a_handshake_that_never_arrives_times_out(
    server: tuple[IpcServer, Collector, str],
) -> None:
    """§2: the handshake is accepted for 5 s. An open socket that never
    identifies itself is how a port scan looks."""
    _, _, url = server

    assert await closed_code(url, None) == CloseCode.HANDSHAKE_TIMEOUT


async def test_a_second_client_is_refused(
    server: tuple[IpcServer, Collector, str],
) -> None:
    """§2: one client. The first shell is the session."""
    _, _, url = server

    async with connect(url) as first:
        await first.send(hello())
        await first.recv()

        assert await closed_code(url, hello()) == CloseCode.ALREADY_CONNECTED


async def test_a_different_protocol_major_is_refused(
    server: tuple[IpcServer, Collector, str],
) -> None:
    _, _, url = server

    assert await closed_code(url, hello(protocol="2.0")) == CloseCode.PROTOCOL_MISMATCH


async def test_a_malformed_protocol_version_is_a_mismatch(
    server: tuple[IpcServer, Collector, str],
) -> None:
    """Not something to interpret generously."""
    _, _, url = server
    frame = json.loads(hello())
    frame["protocol"] = "banana"

    assert await closed_code(url, json.dumps(frame)) == CloseCode.PROTOCOL_MISMATCH


async def test_a_minor_version_difference_is_accepted(
    server: tuple[IpcServer, Collector, str],
) -> None:
    """A shell one minor version ahead still works, which is the point of
    comparing majors."""
    _, _, url = server

    async with connect(url) as client:
        await client.send(hello(protocol="1.7"))
        reply = json.loads(await client.recv())

    assert reply["type"] == "hello.ok"


async def test_a_browser_origin_is_rejected_before_any_frame(
    server: tuple[IpcServer, Collector, str],
) -> None:
    """The threat in `04-security-privacy.md` §3, exactly: a page on the web
    opens a WebSocket to localhost. A browser always sends `Origin`, so the
    connection never becomes a WebSocket at all."""
    _, _, url = server

    with pytest.raises(InvalidStatus) as rejected:
        async with connect(url, additional_headers={"Origin": "https://evil.example"}):
            pass

    assert rejected.value.response.status_code == 403


@pytest.mark.parametrize("origin", [SHELL_ORIGIN, DEV_SERVER_ORIGIN])
async def test_the_shell_s_own_origin_is_accepted(
    server: tuple[IpcServer, Collector, str], origin: str
) -> None:
    """The shell connects from its web view, which sends an origin like any
    other: the installed one, or the development server's in a checkout."""
    _, _, url = server

    async with connect(url, additional_headers={"Origin": origin}) as client:
        await client.send(hello())
        reply = json.loads(await client.recv())

    assert reply["type"] == "hello.ok"


async def test_another_path_is_not_served(
    server: tuple[IpcServer, Collector, str],
) -> None:
    ipc, _, _ = server

    with pytest.raises(InvalidStatus) as rejected:
        async with connect(f"ws://127.0.0.1:{ipc.port}/admin"):
            pass

    assert rejected.value.response.status_code == 404


async def test_an_enormous_frame_is_closed_rather_than_parsed(
    server: tuple[IpcServer, Collector, str],
) -> None:
    """A megabyte limit that is only checked after the frame is in memory is
    not a limit; websockets drops the connection at the frame layer."""
    _, _, url = server

    async with connect(url, max_size=None) as client:
        await client.send(hello())
        await client.recv()
        await client.send(json.dumps({"type": "ping", "junk": "x" * (2 * 1024 * 1024)}))
        with pytest.raises(ConnectionClosed):
            await client.recv()


async def test_a_malformed_frame_does_not_end_the_session(
    server: tuple[IpcServer, Collector, str],
) -> None:
    """One bad message from the shell is a bug in the shell, not a reason to
    drop a session the user is in the middle of."""
    _, collector, url = server

    async with connect(url) as client:
        await client.send(hello())
        await client.recv()
        await client.send("{not json")
        await client.send(Ping().model_dump_json())
        await asyncio.sleep(0.1)

    assert [type(frame).__name__ for frame in collector.frames] == ["Hello", "Ping"]


async def test_a_shell_message_replayed_at_the_core_is_rejected(
    server: tuple[IpcServer, Collector, str],
) -> None:
    """The core accepts `to_core` messages only, so a `state.changed` sent to
    the core is rejected by type rather than merely ignored."""
    _, collector, url = server

    async with connect(url) as client:
        await client.send(hello())
        await client.recv()
        await client.send(
            json.dumps(
                {
                    "protocol": "1.0",
                    "type": "state.changed",
                    "payload": {"state": "acting", "reason": "hotkey"},
                }
            )
        )
        await asyncio.sleep(0.1)

    assert [type(frame).__name__ for frame in collector.frames] == ["Hello"]


# Starting at all


async def test_the_core_refuses_to_start_without_a_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Not a warning and not a fallback: a core that accepts connections
    without a token is a core any web page can drive."""
    monkeypatch.delenv("SCOUT_IPC_TOKEN", raising=False)

    with pytest.raises(TokenMissingError):
        IpcServer(Collector())


async def test_a_short_token_is_refused() -> None:
    with pytest.raises(TokenMissingError):
        IpcServer(Collector(), token="short")


async def test_the_token_comes_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """How the shell passes it: in the environment of the process it starts,
    never on the command line, where every other process can read it."""
    monkeypatch.setenv("SCOUT_IPC_TOKEN", TOKEN)
    ipc = IpcServer(Collector())
    await ipc.start(announce=False)
    url = f"ws://127.0.0.1:{ipc.port}/ipc"

    try:
        async with connect(url) as client:
            await client.send(hello())
            reply = json.loads(await client.recv())
    finally:
        await ipc.stop()

    assert reply["type"] == "hello.ok"


async def test_the_port_is_on_loopback_and_not_fixed() -> None:
    """`02-architecture.md` §3: 127.0.0.1 and a random port. Two cores running
    at once must not fight over a port, and nothing off this machine may
    reach either."""
    first = IpcServer(Collector(), token=TOKEN)
    second = IpcServer(Collector(), token=TOKEN)
    await first.start(announce=False)
    await second.start(announce=False)

    try:
        assert first.port != second.port
        with pytest.raises((OSError, TimeoutError, websockets.exceptions.WebSocketException)):
            async with await asyncio.wait_for(
                connect(f"ws://{_external_address()}:{first.port}/ipc"), timeout=3
            ):
                pass
    finally:
        await first.stop()
        await second.stop()


def _external_address() -> str:
    """This machine's own LAN address, to prove the socket is not on it."""
    import socket  # noqa: PLC0415 - only this test needs it

    return socket.gethostbyname(socket.gethostname())


async def test_the_port_line_is_written_for_the_shell(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """§2 step 3: one line on stdout, and the shell is parsing it."""
    ipc = IpcServer(Collector(), token=TOKEN)
    port = await ipc.start()
    try:
        written = capsys.readouterr().out
    finally:
        await ipc.stop()

    # Its own line: structlog writes to stdout too, and the shell reads lines.
    assert f"SCOUT_IPC_PORT={port}" in written.splitlines()


async def test_the_token_is_never_written_to_stdout(
    capsys: pytest.CaptureFixture[str],
) -> None:
    ipc = IpcServer(Collector(), token=TOKEN)
    await ipc.start()
    url = f"ws://127.0.0.1:{ipc.port}/ipc"
    try:
        async with connect(url) as client:
            await client.send(hello())
            await client.recv()
        written = capsys.readouterr()
    finally:
        await ipc.stop()

    assert TOKEN not in written.out
    assert TOKEN not in written.err


# The core as the shell starts it


async def test_the_core_without_a_token_exits_rather_than_listening(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Running `python -m scout` by hand is not a supported way to serve a
    shell, and the core says so instead of opening a port nothing owns."""
    from scout.main import main  # noqa: PLC0415 - only this test starts the core

    monkeypatch.delenv("SCOUT_IPC_TOKEN", raising=False)

    assert await main([]) == 2


async def test_health_reports_without_listening(monkeypatch: pytest.MonkeyPatch) -> None:
    """How an installation is checked without a shell."""
    from scout.main import main  # noqa: PLC0415 - only this test starts the core

    monkeypatch.delenv("SCOUT_IPC_TOKEN", raising=False)

    assert await main(["--health"]) == 0


@pytest.mark.usefixtures("machine")
async def test_a_ping_is_answered() -> None:
    """Liveness: the shell's watchdog uses it to notice a core that is up but
    stuck, which looks nothing like a core that has exited.

    This builds the core's own session handler rather than the test collector,
    so what answers here is the code that answers in a real run.
    """
    from scout.main import _Session  # noqa: PLC0415 - the handler under test

    async with EventBus() as bus:
        session = _Session(bus)
        session.server = IpcServer(session.handle, token=TOKEN)
        await session.server.start(announce=False)
        url = f"ws://127.0.0.1:{session.server.port}/ipc"
        try:
            async with connect(url) as client:
                await client.send(hello())
                await client.recv()
                await client.send(Ping().model_dump_json())
                answer = json.loads(await asyncio.wait_for(client.recv(), timeout=5))
        finally:
            await session.server.stop()

    assert answer["type"] == "pong"
