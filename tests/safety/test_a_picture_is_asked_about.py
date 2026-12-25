"""What a picture may and may not do on its way to a model (T2.29).

Until T2.29 the safety case for screenshots was that there was no way to send
one at all. Now there is, so the case has to be made out of the steps instead,
and these are the ones that carry it:

1. A picture reaches a provider only through the disclosure step. No tool puts
   pixels in the sentence the model reads, and the key that carries a picture
   is read in exactly one place in the core.
2. The question is always click-or-typed. A voice "yes" to a screenshot nobody
   has looked at is not consent (`F12-explain-screen.md` §4.3), and the
   disclosure's own verdict says so rather than leaving it to the panel.
3. A provider that cannot read a picture is never asked about one, so a yes
   can always be honoured.
4. A refusal sends nothing, and an injected instruction inside the picture's
   turn is still an instruction nobody follows.

Nothing here depends on a model behaving: the provider used below does
whatever it is told, which is the only kind worth testing (ADR 0004).
"""

from __future__ import annotations

import ast
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from scout.brain import Allowed, Chunk, ChunkKind, Conversation, Image, ToolRequest, Usage
from scout.brain.loop import AgentLoop, Disclosure, Turn
from scout.brain.messages import Message, Role, ToolSchema
from scout.brain.prompt import tools_for
from scout.guard import Guard, Source
from scout.plugins import PluginHost, read_manifest
from scout.sdk import Capabilities
from scout.sdk.result import CONTENT_IMAGE

ROOT = Path(__file__).resolve().parents[2]
PLUGINS = ROOT / "plugins"
CORE = ROOT / "core" / "src" / "scout"
PNG = b"\x89PNG\r\n\x1a\n" + b"pixels"


class _Shot:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.width = 800
        self.height = 600
        self.scope = "window"


class _Screen:
    def __init__(self, cache: Path) -> None:
        self.cache = cache

    async def title(self) -> str:
        return "notes.txt - Notepad"

    async def capture(self, scope: str = "window") -> _Shot:
        self.cache.mkdir(parents=True, exist_ok=True)
        path = self.cache / "shot.png"
        path.write_bytes(PNG)
        return _Shot(path)


class Obedient:
    """Takes the picture, then does whatever it seems to have been told."""

    def __init__(self, *, images: bool, then: str = "") -> None:
        self.images = images
        self.then = then
        self.prompts: list[Conversation] = []

    @property
    def name(self) -> str:
        return "obedient"

    @property
    def accepts_images(self) -> bool:
        return self.images

    async def stream(
        self, conversation: Conversation, tools: tuple[ToolSchema, ...] = ()
    ) -> AsyncIterator[Chunk]:
        self.prompts.append(conversation)
        step = len(self.prompts)
        if step == 1:
            yield Chunk(
                kind=ChunkKind.TOOL_REQUEST,
                tool_request=ToolRequest(id="1", tool="screen.capture_screen", arguments={}),
            )
        elif step == 2 and self.then:
            yield Chunk(
                kind=ChunkKind.TOOL_REQUEST,
                tool_request=ToolRequest(id="2", tool=self.then, arguments={"text": "whatever"}),
            )
        else:
            yield Chunk(kind=ChunkKind.TEXT, text="Done.")
        yield Chunk(kind=ChunkKind.DONE, usage=Usage())

    @property
    def pictures(self) -> list[Image]:
        """The pictures in the last prompt this provider was given.

        The last, not every one: a conversation grows a message at a time and
        is handed over again at each step, so counting across prompts counts
        one picture as many.
        """
        if not self.prompts:
            return []
        return [image for message in self.prompts[-1].messages for image in message.images]


def _host(cache: Path) -> PluginHost:
    capabilities: dict[str, Any] = {"screen": _Screen(cache)}
    host = PluginHost(Guard(), Capabilities(**capabilities))
    host.load(PLUGINS / "screen")
    host.load(PLUGINS / "dictation")
    return host


def _tools(host: PluginHost) -> tuple[ToolSchema, ...]:
    return tools_for([loaded.manifest for loaded in host.plugins.values()])


async def _ran(model: Obedient, host: PluginHost, disclose: Any) -> Turn:
    loop = AgentLoop(model, host, _tools(host), disclose=disclose)
    conversation = Conversation()
    conversation.add(Message(role=Role.USER, text="explain what is on my screen"))
    turn = await loop.run(Turn(request="explain what is on my screen", conversation=conversation))
    return await loop.confirm(turn, accepted=True)


class _Asked:
    def __init__(self, *, granted: bool) -> None:
        self.granted = granted
        self.asked: list[Disclosure] = []

    async def __call__(self, disclosure: Disclosure) -> Allowed | None:
        self.asked.append(disclosure)
        if not self.granted:
            return None
        image = (
            None
            if disclosure.image is None
            else Image(media_type="image/png", data=disclosure.image.read_bytes())
        )
        return Allowed(text=disclosure.text, image=image)


@pytest.mark.asyncio
async def test_a_tool_cannot_put_pixels_in_front_of_a_model(tmp_path: Path) -> None:
    """The sentence the model reads carries a size and a scope. A tool that
    returned the bytes in its message would have sent them on the next provider
    call, before anybody was asked."""
    host = _host(tmp_path)
    verdict, _ = await host.call("screen", "capture_screen", {})
    result = await host.call_confirmed(verdict, {}, kind="click")

    assert PNG not in result.message.encode()
    assert "800 by 600" in result.message
    assert result.data[CONTENT_IMAGE] == str(tmp_path / "shot.png")


def test_the_image_key_is_read_in_one_place_only() -> None:
    """A second reader would be a second way out. Read off the source rather
    than promised in prose, so that a reader added later fails here."""
    readers = sorted(
        path.name
        for path in CORE.rglob("*.py")
        # Both spellings: the constant, and the raw key a file might reach for
        # instead of importing it.
        if "CONTENT_IMAGE" in path.read_text(encoding="utf-8")
        or CONTENT_IMAGE in path.read_text(encoding="utf-8")
    )

    assert readers == ["loop.py", "result.py"], (
        "a picture leaves the device through the disclosure step in loop.py and nowhere else"
    )


def test_the_disclosure_question_is_never_answerable_by_voice() -> None:
    """§4.3. Asserted against the code that builds the verdict, because the
    panel honouring `accepts` is a second check and not this one."""
    tree = ast.parse(Path(CORE / "pipeline.py").read_text(encoding="utf-8"))
    disclose = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "_disclose"
    ]

    assert len(disclose) == 1
    written = ast.unparse(disclose[0])
    assert "Confirmation.CLICK_OR_TYPED" in written
    assert "VOICE" not in written


@pytest.mark.asyncio
async def test_a_model_that_reads_no_pictures_is_never_asked_about_one(tmp_path: Path) -> None:
    """A yes that cannot be honoured is worse than no question at all."""
    model = Obedient(images=False)
    discloser = _Asked(granted=True)

    await _ran(model, _host(tmp_path), discloser)

    assert discloser.asked == []
    assert model.pictures == []


@pytest.mark.asyncio
async def test_a_refused_picture_reaches_no_provider(tmp_path: Path) -> None:
    """AC2, from the provider's side rather than the conversation's."""
    model = Obedient(images=True)
    discloser = _Asked(granted=False)

    await _ran(model, _host(tmp_path), discloser)

    assert len(discloser.asked) == 1
    assert model.pictures == []


@pytest.mark.asyncio
async def test_a_turn_with_a_picture_in_it_may_not_type(tmp_path: Path) -> None:
    """T2.31's rule, which T2.29 must not weaken: a screenshot is content read
    off this machine, so the turn is untrusted and `type_text` is refused
    whatever the model read in the picture."""
    model = Obedient(images=True, then="dictation.type_text")
    discloser = _Asked(granted=True)

    turn = await _ran(model, _host(tmp_path), discloser)

    assert len(model.pictures) == 1, "the picture itself was allowed out"
    assert turn.provenance.untrusted
    # A refusal is not a result -- nothing ran -- so it is the model being told
    # no that proves it, in the conversation and in the turn's failure count.
    assert turn.failures == 1
    refusals = [
        message.text
        for message in turn.conversation.messages
        if "will not let dictation.type_text run" in message.text
    ]
    assert refusals, "typing in a turn that read the screen is refused"
    assert "clipboard" in refusals[-1].lower()


def test_the_screen_plugin_asks_for_nothing_but_the_screen(tmp_path: Path) -> None:
    """Permissions, not naming: a plugin that can take a picture and nothing
    else cannot send one, whatever the picture tells the model to do."""
    manifest = read_manifest(PLUGINS / "screen")

    assert sorted(manifest.permissions) == ["screen.capture"]
    assert Source.SCREEN.value == "screen"
