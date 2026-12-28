"""A task on a website, through the real pipeline, Guard and plugin (F20).

The model is a list of replies and the page a list of controls, so nothing
leaves the machine and no browser is opened.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Mapping
from pathlib import Path
from typing import Any

import pytest

from scout.brain.messages import Conversation, ToolRequest, ToolSchema
from scout.brain.provider import Chunk, ChunkKind, Usage
from scout.capabilities.browse.rules import Control, controls_from
from scout.capabilities.browse.session import BrowserSession
from scout.guard import Guard
from scout.ipc.messages import ConfirmationAnsweredPayload
from scout.pipeline import Pipeline
from scout.plugins import PluginHost
from scout.router import RuleRouter
from scout.sdk import Capabilities

PLUGIN = Path(__file__).resolve().parents[2] / "plugins" / "browser"
SITE = "https://portal.college.edu/home"


class FakePage:
    def __init__(self, *raw: Mapping[str, Any], text: str = "Attendance 82%") -> None:
        self.url = "about:blank"
        self.closed = False
        self.raw = list(raw)
        self.words = text
        self.done: list[str] = []

    async def goto(self, url: str) -> None:
        self.url = url

    async def text(self) -> str:
        return self.words

    async def controls(self) -> list[Control]:
        return controls_from(self.raw)

    async def click(self, index: int) -> None:
        self.done.append(f"click {self.raw[index]['label']}")

    async def fill(self, index: int, text: str) -> None:
        self.done.append(f"fill {self.raw[index]['label']} {text}")

    async def close(self) -> None:
        self.closed = True


class Model:
    def __init__(self, replies: list[list[Chunk]]) -> None:
        self._replies = replies
        self.calls = 0

    name = "scripted"
    accepts_images = False

    async def stream(
        self, conversation: Conversation, tools: tuple[ToolSchema, ...] = ()
    ) -> AsyncIterator[Chunk]:
        self.calls += 1
        for chunk in self._replies.pop(0) if self._replies else []:
            yield chunk
        yield Chunk(kind=ChunkKind.DONE, usage=Usage(prompt_tokens=1, reply_tokens=1))


def asks(tool: str, **arguments: str) -> list[Chunk]:
    request = ToolRequest(id=f"call-{tool}", tool=f"browser.{tool}", arguments=arguments)
    return [Chunk(kind=ChunkKind.TOOL_REQUEST, tool_request=request)]


def says(text: str) -> list[Chunk]:
    return [Chunk(kind=ChunkKind.TEXT, text=text)]


class Shell:
    """Says yes to every question, and keeps what it was sent."""

    def __init__(self, *answers: bool) -> None:
        self.frames: list[Any] = []
        self.answers = list(answers)
        self.pipeline: Pipeline | None = None

    async def __call__(self, frame: Any) -> None:
        self.frames.append(frame)
        if frame.type == "confirmation.requested":
            granted = self.answers.pop(0) if self.answers else True
            asyncio.get_running_loop().call_soon(self._answer, frame.payload, granted)

    def _answer(self, asked: Any, granted: bool) -> None:
        assert self.pipeline is not None
        self.pipeline.answer_confirmation(
            ConfirmationAnsweredPayload(
                confirmation_id=asked.confirmation_id,
                granted=granted,
                kind="click",
                typed_text=None,
            )
        )

    def of(self, kind: str) -> list[Any]:
        return [frame.payload for frame in self.frames if frame.type == kind]


def a_task(
    page: FakePage, tmp_path: Path, replies: list[list[Chunk]], *answers: bool
) -> tuple[Pipeline, Shell, BrowserSession, Model]:
    async def launch(profile: Path) -> FakePage:
        return page

    async def resolve(host: str) -> list[str]:
        return ["93.184.216.34"]

    browser = BrowserSession(launch, tmp_path / "profile", resolve=resolve)
    guard = Guard()
    host = PluginHost(guard, Capabilities(automation=browser))
    host.load(PLUGIN)
    shell, model = Shell(*answers), Model(replies)
    pipeline = Pipeline(
        send=shell, host=host, router=RuleRouter(host.rules), guard=guard, provider=model
    )
    shell.pipeline = pipeline
    return pipeline, shell, browser, model


async def already_open(browser: BrowserSession) -> None:
    await browser.preview("open_page", {"url": SITE})
    await browser.act("open_page", {"url": SITE})


@pytest.mark.asyncio
async def test_the_question_names_the_site_and_shows_what_will_be_typed(tmp_path: Path) -> None:
    page = FakePage({"kind": "field", "type": "text", "label": "Name"})
    pipeline, shell, browser, _ = a_task(
        page, tmp_path, [asks("fill", label="Name", text="Asha Kale")]
    )
    await already_open(browser)

    await pipeline.typed("put my name in on the portal")

    (asked,) = shell.of("confirmation.requested")
    assert asked.summary == "Fill in Name on portal.college.edu?"
    assert asked.args_preview == {"label": "Name", "text": "***", "site": "portal.college.edu"}
    (draft,) = shell.of("draft.ready")
    assert (draft.text, draft.destination) == ("Asha Kale", "page")
    assert page.done == ["fill Name Asha Kale"]
