"""A stand-in for Ollama on a local port, and a record of every host spoken to.

A real server rather than a replaced client, so that what is tested is where the
words actually go.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import httpx
import pytest

LOCAL = {"name": "qwen3:4b"}
SAYS = {"message": {"content": "It is on your laptop."}}
DONE = {"message": {"content": ""}, "done": True, "prompt_eval_count": 90, "eval_count": 6}


class FakeOllama:
    def __init__(self) -> None:
        self.models: list[dict[str, Any]] = [LOCAL]
        self.capabilities = ["completion", "tools"]
        self.reply: list[dict[str, Any]] = [SAYS, DONE]
        self.then: list[list[dict[str, Any]]] = []
        """The answers after that one, in order. The last is given for good."""
        self.asked: list[dict[str, Any]] = []
        """What `/api/chat` was sent."""
        self.arrived = threading.Event()
        self.release = threading.Event()
        self.release.set()
        """Cleared by a test that wants the answer to wait."""
        self.url = ""

    def answer(self, path: str, body: dict[str, Any]) -> bytes:
        if path == "/api/tags":
            return json.dumps({"models": self.models}).encode()
        if path == "/api/show":
            return json.dumps({"capabilities": self.capabilities}).encode()
        self.asked.append(body)
        self.arrived.set()
        self.release.wait(10)
        reply = self.reply
        if self.then:
            self.reply = self.then.pop(0)
        return "".join(json.dumps(each) + "\n" for each in reply).encode()


@contextmanager
def fake_ollama() -> Iterator[FakeOllama]:
    ollama = FakeOllama()

    class Handler(BaseHTTPRequestHandler):
        def _reply(self) -> None:
            length = int(self.headers.get("content-length", 0))
            body = json.loads(self.rfile.read(length) or b"{}")
            answer = ollama.answer(self.path, body)
            self.send_response(200)
            self.send_header("content-length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        do_GET = do_POST = _reply  # noqa: N815 - the names the standard library calls

        def log_message(self, *_: object) -> None:
            """Nothing: the default writes to the terminal."""

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    ollama.url = f"http://127.0.0.1:{server.server_port}"
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
    thread.start()
    try:
        yield ollama
    finally:
        ollama.release.set()
        server.shutdown()
        server.server_close()
        thread.join()


def hosts_spoken_to(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every host an HTTP request goes to from here on. One that is not this
    laptop is refused, so that a failing test sends nothing either."""
    spoken: list[str] = []
    real = httpx.AsyncHTTPTransport.handle_async_request

    async def watched(self: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:
        spoken.append(request.url.host)
        if request.url.host != "127.0.0.1":
            raise httpx.ConnectError("refused by the test")
        return await real(self, request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", watched)
    return spoken
