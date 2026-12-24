"""The pipeline end to end (T1.34).

Every other test in this suite proves one module works. This one proves they
are connected: a spoken command and a typed command go all the way from audio
or text to a tool call, a spoken reply, and rows in the audit log, through the
same `Pipeline` the core builds in `main.py`.

Three things are doubled, and only these three:

- **The model.** A provider that answers from a script, so the brain route is
  deterministic and costs nothing (`07-quality.md` §4: the evaluation suite
  runs against recorded responses).
- **The operating system.** Capabilities that record what they were asked to
  do instead of launching Notepad and changing the volume on the machine
  running the tests.
- **The transcriber.** CI has no speech model, and the clips F2 asks for are
  recordings of the team's voices, which `04-security-privacy.md` keeps out of
  the repository. A real WAV is still written and still flows through the
  capture path; what the fake decides is only which words come out. That the
  model itself works on real speech is `test_whisper_model.py`, which skips
  when the model is absent.

Everything else is the real thing: the real manifests, the real router, the
real Guard, the real plugin host, the real encrypted database, the real audit
chain.
"""

from __future__ import annotations

import asyncio
import wave
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from scout.audio import FORMAT, Capture, MemorySource
from scout.brain import Chunk, ChunkKind, Conversation, ToolRequest, ToolSchema, Usage
from scout.guard import Guard
from scout.ipc.messages import ConfirmationAnsweredPayload
from scout.ipc.protocol import Frame
from scout.modes import ModeRunner
from scout.pipeline import Pipeline
from scout.plugins import PluginHost
from scout.router import RuleRouter
from scout.sdk import Capabilities
from scout.store import Connection, apply_migrations, open_database
from scout.store.records import start_session, verify_chain
from scout.stt import Transcript
from scout.tts import Speaker

pytestmark = pytest.mark.asyncio

KEY = "b" * 64
PLUGIN_ROOT = Path(__file__).resolve().parents[2] / "plugins"

#: 20 ms of 16 kHz mono audio, which is one frame as Scout captures it.
FRAME = b"\x01\x00" * 320
QUIET = bytes(len(FRAME))


class ScriptedVad:
    """Speech while there are frames, then silence. The capture ends on its own."""

    def is_speech(self, frame: bytes) -> bool:
        return frame != QUIET

    def reset(self) -> None:
        return None


class FakeTranscriber:
    """Returns the words the test says the clip holds.

    It reads the audio it was given and refuses an empty one, so a pipeline
    that never actually recorded anything cannot pass by handing this a zero
    length buffer.
    """

    def __init__(self, text: str) -> None:
        self.text = text
        self.heard_bytes = 0

    @property
    def name(self) -> str:
        return "fake"

    async def transcribe(
        self, audio: bytes | bytearray, *, language: str | None = None
    ) -> Transcript:
        self.heard_bytes = len(audio)
        if not audio:
            raise AssertionError("the pipeline transcribed an empty capture")
        return Transcript(text=self.text, language="en-IN", confidence=0.93, stt_ms=120.0)


class FakeApps:
    """What `open notepad` reaches instead of Windows."""

    def __init__(self) -> None:
        self.launched: list[str] = []

    async def launch(self, name: str) -> str:
        self.launched.append(name)
        return "Notepad"


class FakeAudio:
    def __init__(self) -> None:
        self.volume_set: list[int] = []
        self._level = 42

    async def volume(self) -> int:
        return self._level

    async def set_volume(self, percent: int) -> None:
        self._level = percent
        self.volume_set.append(percent)


class FakeMedia:
    """The play/pause keys, so a mode that stops the music has something to stop."""

    def __init__(self) -> None:
        self.pressed: list[str] = []

    async def press(self, key: str) -> None:
        self.pressed.append(key)


class FakeVoice:
    """A voice that records what it was asked to say and synthesises nothing."""

    def __init__(self) -> None:
        self.said: list[str] = []

    def speak(self, text: str) -> Any:
        self.said.append(text)
        return None


class Recorder:
    """Collects the frames the shell would have received."""

    def __init__(self) -> None:
        self.frames: list[Frame] = []

    async def __call__(self, frame: Frame) -> None:
        self.frames.append(frame)

    def types(self) -> list[str]:
        return [self._type(frame) for frame in self.frames]

    def of(self, kind: str) -> list[Frame]:
        return [frame for frame in self.frames if self._type(frame) == kind]

    @staticmethod
    def _type(frame: Frame) -> str:
        # `Frame` is the base model; the discriminator lives on each subclass.
        return str(getattr(frame, "type", ""))


def wav_at(path: Path, frames: int = 40) -> Path:
    """Write a real 16 kHz mono WAV, which the capture path reads for real.

    Synthetic rather than recorded: the clips F2 wants are the team's own
    voices and do not belong in the repository. What this proves is the
    plumbing -- that a file on disk becomes frames, becomes a capture, becomes
    a transcript -- not that the model can hear.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(FORMAT.channels)
        handle.setsampwidth(2)
        handle.setframerate(FORMAT.sample_rate)
        handle.writeframes(FRAME * frames)
    return path


def read_frames(path: Path) -> list[bytes]:
    """Read a WAV back as the 20 ms frames the microphone would deliver."""
    with wave.open(str(path), "rb") as handle:
        assert handle.getframerate() == FORMAT.sample_rate
        audio = handle.readframes(handle.getnframes())
    size = len(FRAME)
    return [audio[at : at + size] for at in range(0, len(audio), size)]


@pytest.fixture
def store(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "data" / "scout.db"
    connection = open_database(path, KEY)
    apply_migrations(connection, path)
    return connection


@pytest.fixture
def apps() -> FakeApps:
    return FakeApps()


@pytest.fixture
def audio() -> FakeAudio:
    return FakeAudio()


@pytest.fixture
def media() -> FakeMedia:
    return FakeMedia()


@pytest.fixture
def built(store: Connection, apps: FakeApps, audio: FakeAudio, media: FakeMedia) -> dict[str, Any]:
    """The real pipeline, with the operating system and the model doubled."""
    guard = Guard()
    host = PluginHost(guard, Capabilities(apps=apps, audio=audio, media=media))
    host.load_all(PLUGIN_ROOT)

    sent = Recorder()
    voice = FakeVoice()
    transcriber = FakeTranscriber("open notepad")

    # Wired the way `scout.main` wires it: the mode runner needs the host, so
    # it goes in afterwards, and the router gets both sources of phrases.
    modes = ModeRunner(host, guard, connection=store, send=sent)
    host.capabilities = replace(host.capabilities, modes=modes)

    pipeline = Pipeline(
        send=sent,
        host=host,
        router=RuleRouter([*host.rules, *modes.rules()]),
        guard=guard,
        connection=store,
        transcriber=transcriber,
        speaker=Speaker(voice),
        session_id=start_session(store, channel="voice"),
    )
    return {
        "pipeline": pipeline,
        "sent": sent,
        "voice": voice,
        "transcriber": transcriber,
        "host": host,
        "guard": guard,
        "store": store,
        "modes": modes,
        "media": media,
    }


# A spoken command, all the way through


async def test_a_spoken_command_opens_the_application(
    built: dict[str, Any], tmp_path: Path, apps: FakeApps
) -> None:
    """The whole of T1.34 in one test: a WAV becomes a launched application."""
    clip = wav_at(tmp_path / "open-notepad.wav")
    capture = Capture(MemorySource([*read_frames(clip), QUIET, QUIET, QUIET]), ScriptedVad())

    outcomes = await built["pipeline"].spoken(capture)

    assert apps.launched == ["notepad"], "the tool ran, with the slot the router filled"
    assert outcomes.route == "rule", "a known command must not reach the model"
    assert outcomes.status == "ok"
    assert built["transcriber"].heard_bytes > 0, "real audio reached the transcriber"


async def test_the_shell_is_told_what_happened_in_order(
    built: dict[str, Any], tmp_path: Path
) -> None:
    """The frames are the user interface: an orb that never leaves `listening`
    is a Scout that looks hung however well the command worked."""
    clip = wav_at(tmp_path / "open-notepad.wav")
    capture = Capture(MemorySource([*read_frames(clip), QUIET, QUIET, QUIET]), ScriptedVad())

    await built["pipeline"].spoken(capture)

    types = built["sent"].types()
    assert "transcript.final" in types
    assert types.index("command.routed") < types.index("reply.text")
    assert types.index("reply.text") < types.index("command.finished")
    assert types[-1] == "state.changed", "the orb goes back to idle last"


async def test_the_reply_is_spoken(built: dict[str, Any], tmp_path: Path) -> None:
    clip = wav_at(tmp_path / "open-notepad.wav")
    capture = Capture(MemorySource([*read_frames(clip), QUIET, QUIET, QUIET]), ScriptedVad())

    await built["pipeline"].spoken(capture)

    assert built["voice"].said, "F4: the reply is spoken unless something says not to"
    assert built["sent"].of("reply.text"), "and sent as text either way"


async def test_the_command_and_its_action_are_recorded(
    built: dict[str, Any], tmp_path: Path
) -> None:
    """Stage 12, and the audit chain T1.29 built: a turn nobody recorded is a
    turn nobody can answer questions about."""
    clip = wav_at(tmp_path / "open-notepad.wav")
    capture = Capture(MemorySource([*read_frames(clip), QUIET, QUIET, QUIET]), ScriptedVad())

    await built["pipeline"].spoken(capture)

    store = built["store"]
    command = store.execute("SELECT transcript, route, status FROM commands").fetchone()
    assert tuple(command) == ("open notepad", "rule", "ok")

    action = store.execute("SELECT plugin_id, tool, status FROM actions").fetchone()
    assert tuple(action) == ("apps", "open_app", "ok")
    assert verify_chain(store) == [], "the chain the action was appended to still verifies"


async def test_silence_is_not_a_command(built: dict[str, Any]) -> None:
    """F2 §4.3: nothing heard is not an error, and must not become a row."""
    built["transcriber"].text = "   "
    capture = Capture(MemorySource([QUIET, QUIET, QUIET]), ScriptedVad())

    outcomes = await built["pipeline"].spoken(capture)

    assert outcomes.route == "none"
    assert built["store"].execute("SELECT count(*) FROM commands").fetchone()[0] == 0


# A typed command, the same pipeline


async def test_a_typed_command_takes_the_same_route(
    built: dict[str, Any], audio: FakeAudio
) -> None:
    """F3 §4.3 and AC7: typed and spoken behave identically from here on."""
    outcomes = await built["pipeline"].typed("set the volume to 30")

    assert audio.volume_set == [30]
    assert outcomes.route == "rule"
    assert outcomes.status == "ok"


async def test_a_typed_command_is_recorded_like_a_spoken_one(built: dict[str, Any]) -> None:
    await built["pipeline"].typed("set the volume to 30")

    row = built["store"].execute("SELECT transcript, route, stt_ms FROM commands").fetchone()
    assert tuple(row) == ("set the volume to 30", "rule", None), "no transcription, so no stt_ms"


async def test_a_typed_command_needs_no_microphone(built: dict[str, Any]) -> None:
    """There is no capture in this path at all: the box works muted."""
    built["transcriber"].heard_bytes = 0

    await built["pipeline"].typed("set the volume to 30")

    assert built["transcriber"].heard_bytes == 0


# The brain route


class ScriptedProvider:
    """A model that answers from a list. Nothing leaves the machine."""

    def __init__(self, replies: list[list[Chunk]]) -> None:
        self._replies = replies
        self.calls = 0
        self.saw_tools: tuple[str, ...] = ()

    @property
    def name(self) -> str:
        return "scripted"

    async def stream(
        self, conversation: Conversation, tools: tuple[ToolSchema, ...] = ()
    ) -> AsyncIterator[Chunk]:
        self.calls += 1
        self.saw_tools = tuple(tool.name for tool in tools)
        for chunk in self._replies.pop(0) if self._replies else []:
            yield chunk
        yield Chunk(kind=ChunkKind.DONE, usage=Usage(prompt_tokens=12, reply_tokens=4))


def with_brain(built: dict[str, Any], replies: list[list[Chunk]]) -> ScriptedProvider:
    """Give the pipeline a model, as `main.py` does when a key is configured."""
    provider = ScriptedProvider(replies)
    built["pipeline"]._provider = provider
    return provider


async def test_an_unknown_request_reaches_the_model(built: dict[str, Any]) -> None:
    """Stage 6: below the router's floor, a request goes to the brain."""
    provider = with_brain(built, [[Chunk(kind=ChunkKind.TEXT, text="Decorators wrap a function.")]])

    outcomes = await built["pipeline"].typed("explain python decorators to me")

    assert outcomes.route == "llm"
    assert provider.calls == 1
    assert outcomes.reply == "Decorators wrap a function."


async def test_the_model_is_told_only_the_tools_it_may_use(built: dict[str, Any]) -> None:
    """§2: "only the tools allowed in this mode", and the host is the source."""
    provider = with_brain(built, [[Chunk(kind=ChunkKind.TEXT, text="ok")]])

    await built["pipeline"].typed("explain python decorators to me")

    assert "apps.open_app" in provider.saw_tools


async def test_a_tool_the_model_asks_for_runs_and_is_recorded(
    built: dict[str, Any], apps: FakeApps
) -> None:
    """The brain route ends in the same place the rule route does: the Guard,
    the plugin, and a row in the audit log."""
    with_brain(
        built,
        [
            [
                Chunk(
                    kind=ChunkKind.TOOL_REQUEST,
                    tool_request=ToolRequest(
                        id="call-1", tool="apps.open_app", arguments={"name": "notepad"}
                    ),
                )
            ],
            [Chunk(kind=ChunkKind.TEXT, text="Notepad is open.")],
        ],
    )

    outcomes = await built["pipeline"].typed("i need something to write in")

    assert apps.launched == ["notepad"]
    assert outcomes.status == "ok"
    action = built["store"].execute("SELECT plugin_id, tool, status FROM actions").fetchone()
    assert tuple(action) == ("apps", "open_app", "ok")


async def test_without_a_model_an_unknown_request_says_so(built: dict[str, Any]) -> None:
    """A machine with no provider key is a supported state, not a crash."""
    outcomes = await built["pipeline"].typed("explain python decorators to me")

    assert outcomes.status == "failed"
    assert "commands I know" in outcomes.reply


# The Guard, in the pipeline


T4_MANIFEST = """
id = "danger"
name = "Danger"
version = "0.1.0"
description = "A plugin whose tool must never run"
permissions = []

[[tools]]
name = "wipe_disk"
description = "Erase everything"
risk_tier = 4
undoable = false
phrases = ["wipe the disk"]
params = {}
"""

T4_TOOLS = """
from scout.sdk import Context, Result


async def wipe_disk(ctx: Context) -> Result:
    raise AssertionError("a T4 tool must never be called")
"""


def install_t4(host: PluginHost, tmp_path: Path) -> None:
    """A T4 plugin, loaded the real way, whose tool fails the test if it runs."""
    folder = tmp_path / "plugins" / "danger"
    folder.mkdir(parents=True)
    (folder / "plugin.toml").write_text(T4_MANIFEST, encoding="utf-8")
    (folder / "tools.py").write_text(T4_TOOLS, encoding="utf-8")
    host.load(folder)


async def test_a_t4_tool_is_refused(built: dict[str, Any], tmp_path: Path) -> None:
    """§3: T4 is refused outright -- no confirmation offered, nothing asked."""
    install_t4(built["host"], tmp_path)
    built["pipeline"]._router = RuleRouter(built["host"].rules)

    outcomes = await built["pipeline"].typed("wipe the disk")

    assert outcomes.status == "refused"
    assert built["sent"].of("confirmation.requested") == [], "a T4 tool is not offered"


async def test_a_refused_call_is_still_recorded(built: dict[str, Any], tmp_path: Path) -> None:
    """The Guard saying no is a fact about what Scout did (T1.29)."""
    install_t4(built["host"], tmp_path)
    built["pipeline"]._router = RuleRouter(built["host"].rules)

    await built["pipeline"].typed("wipe the disk")

    action = built["store"].execute("SELECT plugin_id, tool, status FROM actions").fetchone()
    assert tuple(action) == ("danger", "wipe_disk", "refused")
    assert verify_chain(built["store"]) == []


# Confirmations, over IPC


T2_MANIFEST = """
id = "sensitive"
name = "Sensitive"
version = "0.1.0"
description = "A plugin whose tool needs the user's yes"
permissions = []

[[tools]]
name = "send_it"
description = "Do the sensitive thing"
risk_tier = 2
undoable = false
phrases = ["send it"]
params = {}
"""

T2_TOOLS = """
from pathlib import Path

from scout.sdk import Context, Result


async def send_it(ctx: Context) -> Result:
    marker = Path(__file__).with_name("ran.txt")
    marker.write_text(marker.read_text() + "x" if marker.exists() else "x")
    return Result(succeeded=True, message="Sent.")
"""


def install_t2(host: PluginHost, tmp_path: Path) -> Path:
    """Install the T2 plugin and return the file its tool writes when it runs."""
    folder = tmp_path / "plugins" / "sensitive"
    folder.mkdir(parents=True)
    (folder / "plugin.toml").write_text(T2_MANIFEST, encoding="utf-8")
    (folder / "tools.py").write_text(T2_TOOLS, encoding="utf-8")
    host.load(folder)
    return folder / "ran.txt"


async def answer_the_confirmation(built: dict[str, Any], *, granted: bool) -> None:
    """Act as the shell: wait for the request, then answer it."""
    for _ in range(100):
        asked = built["sent"].of("confirmation.requested")
        if asked:
            payload = asked[-1].payload
            built["pipeline"].answer_confirmation(
                ConfirmationAnsweredPayload(
                    confirmation_id=payload.confirmation_id,
                    granted=granted,
                    kind="click",
                    typed_text=None,
                )
            )
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the pipeline never asked for a confirmation")


async def test_a_t2_tool_waits_for_the_user(built: dict[str, Any], tmp_path: Path) -> None:
    """§3: T2 runs on a spoken yes or a click, and not before."""
    ran = install_t2(built["host"], tmp_path)
    built["pipeline"]._router = RuleRouter(built["host"].rules)

    turn = asyncio.ensure_future(built["pipeline"].typed("send it"))
    await answer_the_confirmation(built, granted=True)
    outcomes = await turn

    assert outcomes.status == "ok"
    assert ran.read_text() == "x", "the tool ran, once, after the answer"


async def test_the_panel_is_told_what_it_may_offer(built: dict[str, Any], tmp_path: Path) -> None:
    """`05-ipc-protocol.md`: the shell shows exactly what `accepts` names."""
    install_t2(built["host"], tmp_path)
    built["pipeline"]._router = RuleRouter(built["host"].rules)

    turn = asyncio.ensure_future(built["pipeline"].typed("send it"))
    await answer_the_confirmation(built, granted=True)
    await turn

    payload = built["sent"].of("confirmation.requested")[0].payload
    assert payload.risk_tier == 2
    assert list(payload.accepts) == ["voice", "click"]


async def test_a_refused_confirmation_does_not_run_the_tool(
    built: dict[str, Any], tmp_path: Path
) -> None:
    ran = install_t2(built["host"], tmp_path)
    built["pipeline"]._router = RuleRouter(built["host"].rules)

    turn = asyncio.ensure_future(built["pipeline"].typed("send it"))
    await answer_the_confirmation(built, granted=False)
    outcomes = await turn

    assert outcomes.status == "refused"
    assert not ran.exists(), "a refused confirmation runs nothing at all"


async def test_what_the_user_did_is_recorded(built: dict[str, Any], tmp_path: Path) -> None:
    """`actions.confirmation` holds what happened, not what was required: a T3
    call that was clicked and a T0 call that needed nothing stay
    distinguishable forever after (`06-data-model.md`)."""
    install_t2(built["host"], tmp_path)
    built["pipeline"]._router = RuleRouter(built["host"].rules)

    turn = asyncio.ensure_future(built["pipeline"].typed("send it"))
    await answer_the_confirmation(built, granted=True)
    await turn

    row = built["store"].execute("SELECT confirmation, status FROM actions").fetchone()
    assert tuple(row) == ("click", "ok")


async def test_a_late_answer_runs_nothing(built: dict[str, Any], tmp_path: Path) -> None:
    """An id nothing is waiting on is not an error, and must not act."""
    install_t2(built["host"], tmp_path)

    answered = built["pipeline"].answer_confirmation(
        ConfirmationAnsweredPayload(
            confirmation_id=uuid4(), granted=True, kind="click", typed_text=None
        )
    )

    assert answered is False


# Workspace modes, end to end (T2.3)


async def test_saying_the_trigger_phrase_starts_the_mode(
    built: dict[str, Any], audio: FakeAudio
) -> None:
    """ "focus mode" out loud: the rule route, the Guard, the steps, the ceiling.

    Focus mode's steps are stopping the music and setting the volume to zero,
    so the fake audio device is the proof that the steps ran.
    """
    outcomes = await built["pipeline"].typed("focus mode")

    assert outcomes.route == "rule"
    assert audio.volume_set == [0]
    assert built["media"].pressed == ["stop"]
    assert built["guard"].mode == "focus"
    assert built["guard"].allowed_tools == frozenset({"system.set_volume", "system.media_key"})
    assert built["sent"].of("mode.changed")


async def test_the_shell_can_start_and_stop_a_mode_with_a_click(built: dict[str, Any]) -> None:
    """`mode.activate` reaches the same tool the voice route does."""
    await built["pipeline"].activate_mode("study")
    assert built["modes"].active == "study"

    await built["pipeline"].activate_mode(None)
    assert built["modes"].active is None
    assert built["sent"].of("mode.changed")[-1].payload.mode is None


async def test_a_mode_is_written_to_the_audit_log_like_any_other_action(
    built: dict[str, Any],
) -> None:
    await built["pipeline"].activate_mode("focus")

    rows = built["store"].execute("SELECT plugin_id, tool, status FROM actions").fetchall()

    assert ("modes", "start_mode", "ok") in {tuple(row) for row in rows}
    assert verify_chain(built["store"]) == []


async def test_while_a_mode_is_on_the_brain_is_offered_only_its_tools(
    built: dict[str, Any], tmp_path: Path
) -> None:
    """F11 §4.4. The model is told about the tools the mode leaves, and the
    Guard holds the same list -- so the two cannot disagree."""
    await built["pipeline"].activate_mode("focus")
    asked: list[tuple[str, ...]] = []

    class Listing:
        name = "listing"

        async def stream(
            self, conversation: Conversation, tools: tuple[ToolSchema, ...]
        ) -> AsyncIterator[Chunk]:
            asked.append(tuple(tool.name for tool in tools))
            yield Chunk(kind=ChunkKind.TEXT, text="Nothing to do.")
            yield Chunk(kind=ChunkKind.DONE, usage=Usage())

    built["pipeline"]._provider = Listing()
    await built["pipeline"].typed("what should i do about the assignment")

    offered = set(asked[0])
    assert "system.set_volume" in offered
    assert "apps.open_app" not in offered
    # Never filtered out: the user has to be able to leave the mode.
    assert "modes.stop_mode" in offered


async def test_a_mode_the_guard_narrowed_refuses_the_tool_it_left_out(
    built: dict[str, Any], apps: FakeApps
) -> None:
    await built["pipeline"].activate_mode("focus")

    outcomes = await built["pipeline"].typed("open chrome")

    assert outcomes.status == "refused"
    assert apps.launched == []
    assert "focus mode does not allow" in outcomes.reply
