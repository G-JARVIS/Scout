"""The IPC server (T1.25).

`05-ipc-protocol.md` §2's handshake, as code. The shell owns the token and the
core owns the port, and the token never touches disk:

1. The shell makes a 32-byte token and starts the core with it in the
   environment.
2. The core binds `127.0.0.1:0` and writes `SCOUT_IPC_PORT=<port>` to stdout.
3. The shell connects to `ws://127.0.0.1:<port>/ipc` and sends `hello` first.
4. The core compares the token in constant time and replies `hello.ok`, or
   closes with 4401 and does not say why.

Every rule in that section is a line here, and each has a test, because this is
the one interface on the machine that something other than Scout can reach.
`04-security-privacy.md` §3 calls that threat "local connection hijack": a
malicious web page can open a WebSocket to localhost, so the port being random
is not protection, the token is.

**What a rejected client is told: nothing.** A close code and no reason. A
server that distinguishes "wrong token" from "no token" or "too late" is a
server that answers questions for whoever is asking.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import os
import sys
from collections.abc import Awaitable, Callable
from typing import Final

from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Request, Response

from scout.ipc.messages import MAX_FRAME_BYTES, Hello, MessageError, parse_frame
from scout.ipc.protocol import PROTOCOL_VERSION, CloseCode, Frame, protocol_major
from scout.log import get_logger
from scout.version import core_version

__all__ = [
    "DEV_SERVER_ORIGIN",
    "HANDSHAKE_SECONDS",
    "PORT_LINE",
    "SHELL_ORIGIN",
    "TOKEN_VARIABLE",
    "IpcServer",
    "TokenMissingError",
    "allowed_origins",
]

log = get_logger(__name__)

MAX_WAITING: Final = 8
"""How many connections may be waiting to say `hello`. The shell needs one."""

TOKEN_VARIABLE: Final = "SCOUT_IPC_TOKEN"  # noqa: S105 - the variable's name, not a token
PORT_LINE: Final = "SCOUT_IPC_PORT"
SHELL_ORIGIN: Final = "http://tauri.localhost"
"""What the installed shell's web view sends on Windows, where Tauri serves the
interface from this host. `tauri://localhost` is the same thing on macOS and
Linux, which Scout does not run on."""
DEV_SERVER_ORIGIN: Final = "http://localhost:1420"
"""`build.devUrl` in `tauri.conf.json`: where `tauri dev` loads the interface."""
HANDSHAKE_SECONDS: Final = 5.0
"""`05-ipc-protocol.md` §2: the handshake is accepted for 5 s."""

MIN_TOKEN_LENGTH: Final = 32
"""A 32-byte token, hex-encoded, is 64 characters; 32 is the floor the
`hello` payload already enforces, and a shorter one means something other than
the shell is starting the core."""

Handler = Callable[[Frame], Awaitable[None]]


def allowed_origins() -> frozenset[str]:
    """Which origins may connect, compared whole and never as a pattern.

    The development server's counts in a checkout only. An installed core has no
    use for it, and on a user's machine that port belongs to whatever is running
    there. The cost is that `tauri dev` cannot drive a *built* core.
    """
    if getattr(sys, "frozen", False):
        return frozenset({SHELL_ORIGIN})
    return frozenset({SHELL_ORIGIN, DEV_SERVER_ORIGIN})


class TokenMissingError(RuntimeError):
    """The core was started without a token.

    Not a warning and not a fallback: a core that accepts connections without a
    token is a core any web page can drive, so it refuses to start.
    """


class IpcServer:
    """One WebSocket server, for one shell.

    Args:
        on_frame: What to do with each validated frame from the shell, the
            accepted `hello` included: connecting is what the briefing and the
            setup status wait for.
        token: The expected token. Taken from the environment when omitted,
            which is how the shell passes it.
        offline: Whether the offline switch is on, for `hello.ok`.
        muted: Whether the microphone is muted, for `hello.ok`.
    """

    def __init__(
        self,
        on_frame: Handler,
        *,
        token: str | None = None,
        host: str = "127.0.0.1",
        offline: Callable[[], bool] = lambda: False,
        muted: Callable[[], bool] = lambda: False,
    ) -> None:
        self._on_frame = on_frame
        self._token = token if token is not None else read_token_from_environment()
        if len(self._token) < MIN_TOKEN_LENGTH:
            raise TokenMissingError(
                f"{TOKEN_VARIABLE} is missing or too short; "
                "the core is started by the shell, which owns the token"
            )
        self._host = host
        self._offline = offline
        self._muted = muted
        self._server: Server | None = None
        self._connection: ServerConnection | None = None
        self._admitted = False
        self._waiting = 0
        self._closed = asyncio.Event()

    @property
    def port(self) -> int:
        """The port the core bound, after `start`."""
        if self._server is None:
            raise RuntimeError("the server has not started")
        return int(next(iter(self._server.sockets)).getsockname()[1])

    @property
    def connected(self) -> bool:
        return self._connection is not None

    async def start(self, *, announce: bool = True) -> int:
        """Bind an ephemeral port and begin accepting the shell.

        Args:
            announce: Whether to write `SCOUT_IPC_PORT=<port>` to stdout, which
                is how the shell learns the port. Off in tests, which read
                `port` directly.
        """
        self._server = await serve(
            self._serve,
            self._host,
            0,
            process_request=self._check_origin,
            max_size=MAX_FRAME_BYTES,
            # The core speaks one path. A connection to anything else is not a
            # shell that is confused; it is something else entirely.
            select_subprotocol=None,
        )
        port = self.port
        if announce:
            # One line, on stdout, exactly as `05-ipc-protocol.md` §2 writes it.
            # The token is never printed, logged or put in a URL.
            print(f"{PORT_LINE}={port}", flush=True)  # noqa: T201 - the documented handshake
        log.info("ipc.listening", port=port)
        return port

    async def stop(self) -> None:
        """Close the connection and the socket."""
        if self._connection is not None:
            await self._connection.close(CloseCode.SHUTTING_DOWN, "")
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
        self._closed.set()
        log.info("ipc.stopped")

    async def send(self, frame: Frame) -> bool:
        """Send one frame to the shell, if it is connected.

        A frame sent while nothing is connected is dropped rather than queued:
        the shell is told the state it needs when it says `hello`, and a queue
        of stale orb states delivered on reconnect would be worse than none.

        Returns:
            Whether there was an open connection to write it to. Most frames
            are worth nothing late and their senders ignore this; a reminder is
            the one that has to be kept until somebody hears it (F14 §4.5).
        """
        if self._connection is None:
            log.debug("ipc.dropped_frame", type=getattr(frame, "type", "?"))
            return False
        with contextlib.suppress(ConnectionClosed):
            await self._connection.send(frame.model_dump_json())
            return True
        return False

    def _check_origin(self, connection: ServerConnection, request: Request) -> Response | None:
        """Reject a bad origin before reading a frame.

        `05-ipc-protocol.md` §2: "The core rejects any connection whose `Origin`
        header is present and is not the shell's own, before reading a frame."
        A browser always sends one, and the shell is a web view, so it does too.
        Only a client that is not a browser leaves it out, and that one still
        has to know the token.
        """
        origins = request.headers.get_all("Origin")
        if origins and (len(origins) > 1 or origins[0] not in allowed_origins()):
            origin = ", ".join(origins)
            log.warning("ipc.origin_rejected", origin=origin)
            return connection.respond(403, "forbidden\n")
        if request.path != "/ipc":
            log.warning("ipc.path_rejected", path=request.path)
            return connection.respond(404, "not found\n")
        return None

    async def _serve(self, connection: ServerConnection) -> None:
        if self._taken() or self._waiting >= MAX_WAITING:
            await self._turn_away(connection)
            return

        self._waiting += 1
        try:
            first = await asyncio.wait_for(connection.recv(), timeout=HANDSHAKE_SECONDS)
        except TimeoutError:
            await connection.close(CloseCode.HANDSHAKE_TIMEOUT, "")
            log.warning("ipc.handshake_timed_out")
            return
        except ConnectionClosed:
            return
        finally:
            self._waiting -= 1

        hello = await self._accept(connection, first)
        if hello is None:
            return
        if self._taken():
            # Another one said its own `hello` while this one was waiting.
            await self._turn_away(connection)
            return

        self._admitted = True
        try:
            await connection.send(self._hello_ok(hello).model_dump_json())
            self._connection = connection
            log.info("ipc.connected")
            # After `hello.ok` and with the connection in place, so whatever the
            # core sends in answer reaches the shell, and reaches it second.
            await self._on_frame(hello)
            await self._read(connection)
        finally:
            self._connection = None
            self._admitted = False
            log.info("ipc.disconnected")

    def _taken(self) -> bool:
        """Whether there is a shell. Asked again after every wait."""
        return self._admitted

    async def _turn_away(self, connection: ServerConnection) -> None:
        """`05-ipc-protocol.md` §2: one client. A second shell is not queued;
        the first one is the session."""
        await connection.close(CloseCode.ALREADY_CONNECTED, "")
        log.warning("ipc.second_client_rejected")

    async def _accept(self, connection: ServerConnection, raw: str | bytes) -> Hello | None:
        """Check the first frame. Returns it, or None if the connection is over."""
        try:
            frame = parse_frame(raw, expect="to_core")
        except MessageError as error:
            # Not echoed: a rejected frame may hold a bad token.
            await connection.close(CloseCode.BAD_TOKEN, "")
            log.warning("ipc.handshake_rejected", problem=error)
            return None

        if not isinstance(frame, Hello):
            # §2 step 5: "Nothing else is accepted first."
            await connection.close(CloseCode.BAD_TOKEN, "")
            log.warning("ipc.handshake_rejected", problem="first_frame_not_hello")
            return None

        try:
            if protocol_major(frame.protocol) != protocol_major(PROTOCOL_VERSION):
                await connection.close(CloseCode.PROTOCOL_MISMATCH, "")
                log.warning("ipc.protocol_mismatch", theirs=frame.protocol)
                return None
        except ValueError:
            await connection.close(CloseCode.PROTOCOL_MISMATCH, "")
            log.warning("ipc.protocol_mismatch", theirs="malformed")
            return None

        # Constant time: a comparison that returns early tells an attacker how
        # much of a guessed token was right (§2 step 6).
        if not hmac.compare_digest(frame.payload.token, self._token):
            await connection.close(CloseCode.BAD_TOKEN, "")
            # The token itself is never logged, right or wrong.
            log.warning("ipc.bad_token", client=frame.payload.client)
            return None

        return frame

    def _hello_ok(self, hello: Hello) -> Frame:
        from scout.ipc.messages import HelloOk, HelloOkPayload  # noqa: PLC0415 - avoids a cycle

        return HelloOk(
            corr_id=hello.id,
            payload=HelloOkPayload(
                core_version=core_version(),
                profile_name="default",
                state="idle",
                mode=None,
                offline=self._offline(),
                muted=self._muted(),
            ),
        )

    async def _read(self, connection: ServerConnection) -> None:
        async for raw in connection:
            try:
                frame = parse_frame(raw, expect="to_core")
            except MessageError as error:
                if "larger than" in str(error):
                    await connection.close(CloseCode.FRAME_TOO_LARGE, "")
                    log.warning("ipc.frame_too_large")
                    return
                # A frame that does not validate is reported and the connection
                # stays open: one malformed message from the shell is a bug in
                # the shell, not a reason to drop the session.
                log.warning("ipc.bad_frame", problem=error)
                continue
            await self._on_frame(frame)


def read_token_from_environment() -> str:
    """The token the shell passed, or an empty string. It can be read once.

    Taken out as it is read: a program Scout starts is given a copy of the
    environment, and an application the user named has no use for the token.
    """
    return os.environ.pop(TOKEN_VARIABLE, "")
