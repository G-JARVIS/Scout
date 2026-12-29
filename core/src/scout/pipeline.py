"""The command pipeline: one request from trigger to recorded outcome (T1.34).

`03-command-pipeline.md` §1 lists twelve stages, and until this module existed
every one of them was implemented and none of them was connected: the router,
the Brain, the Guard, the plugin host, the listener and the store each worked
and each was reachable only from its own tests. This file is the only place
that knows the order they go in.

What it owns:

- a trigger (`capture.start`) or typed text (`command.submit`) starts a turn;
- audio is captured, transcribed, and destroyed by `transcribe_capture`;
- dictation types, the rule router calls a tool directly, anything else goes
  to the Brain;
- every tool call goes through the Guard, and a T2 or T3 call becomes a
  `confirmation.requested` frame and waits for the shell's answer;
- the reply is spoken and sent as `reply.text`;
- the command, its actions and its timings are recorded (T1.29);
- `command.finished` closes the turn, whatever happened.

What it deliberately does not own: how to transcribe, how to match a phrase,
what a tier means, what a tool does. Those are the modules it calls. This file
is sequencing and nothing else, which is why it can be read in one sitting.

One request at a time. A second trigger while a turn is running cancels the
first (F1 §4) rather than interleaving, because two turns sharing one
microphone, one Guard and one audit chain is not a feature anybody asked for.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager, nullcontext, suppress
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any, Final, Literal, Protocol, cast, runtime_checkable
from uuid import UUID, uuid4

from scout.audio import Capture, CaptureResult, MicrophoneError, MutedError, StopReason
from scout.audio.level import follow
from scout.brain import AgentLoop, Allowed, Ending, PromptInputs, Provider, Turn, build, tools_for
from scout.brain.loop import Disclosure
from scout.brain.messages import Image, ToolSchema
from scout.cancel import Cancellation, CancelledBy, is_stop_word
from scout.capabilities.cleanup import presses_a_key
from scout.config import Settings
from scout.guard import (
    MODES_PLUGIN,
    Confirmation,
    Guard,
    Outcome,
    Provenance,
    Source,
    Tier,
    Verdict,
    accepts,
    typed_yes,
)
from scout.ipc import messages as m
from scout.ipc.protocol import ConfirmationKind, Frame, OrbState
from scout.log import get_logger
from scout.modes import START_TOOL
from scout.plugins import PluginHost
from scout.plugins.wording import question
from scout.privacy import mask
from scout.router import Decision, RuleRouter
from scout.sdk import Result
from scout.sdk.result import SHOT
from scout.store import Connection
from scout.store.action_log import CannotUndoError, to_undo
from scout.store.records import (
    finish_command,
    mask_arguments,
    record_action,
    record_command,
    record_message,
)
from scout.stt import Transcriber, Transcript, engine_language, transcribe_capture
from scout.timing import Stage, Timeline
from scout.tts import Speaker

log = get_logger(__name__)

#: How long the shell has to answer a confirmation before the turn gives up.
#:
#: The spec sets no figure. Sixty seconds is the agent loop's own wall clock
#: (§4), and a confirmation that outlived the request that asked for it would
#: let a user approve an action whose turn had already been recorded as over.
DISCLOSURE_PLUGIN = "disclosure"
"""What the audit row and the confirmation call the core's own ask.

Not a plugin: no plugin can send anything anywhere, and the decision to put
content in a prompt is the core's. It is spelled like one so that
`actions.plugin_id` has something true in it -- `06-data-model.md` requires the
column -- and so that a row recording what left the device is easy to find.
"""

MEDIA_TYPES: Final = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
"""What a picture's file name says it is.

Scout only ever writes PNGs (`capabilities/screen.py`), so this is one entry
and two spare: a provider is told the type because it has to decode the bytes,
and guessing wrong there is a provider error rather than a wrong picture.
"""

MOST_SHARED = 100_000
"""How much of the content one yes may send, and so how much the preview holds.

The same figure for both, because a yes covers what the user could have read:
the panel scrolls, and nothing is sent that is not in it (T2.69). It is as much
as the clipboard is ever read (`capabilities/clipboard.py`).
"""

CONFIRMATION_SECONDS = 60.0

#: What a turn is called in the `commands` row when nothing ran.
NOTHING_HEARD = "nothing was heard"

#: Where dictated text goes when nothing else was injected (F5, T2.30). The
#: plugin and the Guard rather than the keyboard capability directly: dictation
#: is a tool call like any other, and a second path to the keyboard would be a
#: path around the Guard.
DICTATION_PLUGIN: Final = "dictation"
DICTATION_TOOL: Final = "type_text"

DRAFTS_PLUGIN: Final = "drafts"
DRAFTS_TOOL: Final = "write_draft"

BROWSER_PLUGIN: Final = "browser"
SHOWN_IN_FULL: Final = {(DRAFTS_PLUGIN, DRAFTS_TOOL): "text", (BROWSER_PLUGIN, "fill"): "text"}
"""Which argument a confirmation has to show whole, and for which tool (T2.38).

`F13-drafts.md` §6: "The confirmation shows the whole draft, not a summary of
it." Since T2.37 the panel's copy of a sensitive argument is masked, and a
draft's text is marked sensitive -- so masking alone would leave the user
agreeing to deliver something they cannot read. `draft.ready` carries the text
instead: once, to the panel, for as long as the question is open, and into
neither the audit log nor the database, which is what `F13-drafts.md` §7 asks
for.

`dictation.type_text` is deliberately **not** here, though its text is marked
sensitive too and T2.37's own task row names it. It is T1 since T2.31, so no
confirmation is ever asked for it and there is no panel to show anything in; a
turn that read a page cannot reach it at all. If its tier ever moves back up,
this table is the place that has to grow a second row, and a test says so.

A table rather than an `if`, because the next tool that puts the user's own
words into the world will need the same thing and should not need new code.
"""


class Sender(Protocol):
    """Sends one frame to the shell. The IPC server, or a list in a test."""

    async def __call__(self, frame: Frame) -> None: ...


class Typist(Protocol):
    """Types dictated text into the focused window (F5).

    An override, for the benchmark and for tests that want the text without a
    keyboard. With none, the dictation route calls the `dictation` plugin, which
    is the real path and the guarded one.
    """

    async def __call__(self, text: str) -> Result: ...


@dataclass(slots=True)
class Pending:
    """A confirmation the shell has been asked for and has not answered."""

    confirmation_id: UUID
    verdict: Verdict
    arguments: dict[str, Any]
    answered: asyncio.Future[m.ConfirmationAnsweredPayload]
    turn: Turn | None = None
    """Set when the Brain asked; absent when the rule route did."""


@dataclass(slots=True)
class Outcomes:
    """What one request produced, for the caller and the tests."""

    command_id: UUID
    transcript: str
    route: str
    status: str
    total_ms: int
    steps: int = 0
    reply: str = ""
    results: list[Result] = field(default_factory=list)
    refusals: list[str] = field(default_factory=list)
    offered_memory: bool = False
    """Whether this turn has asked its one question about a memory (F15 §12)."""
    spoken: bool = False
    """Whether anything this turn said was read aloud."""


@runtime_checkable
class Recollection(Protocol):
    """The part of memory the pipeline needs: the lines for one request.

    A protocol rather than `Keeper`, because the pipeline has no business
    knowing how a memory is stored or embedded -- only that something can hand
    it the few that matter for this turn.
    """

    async def for_prompt(self, query: str) -> tuple[str, ...]: ...


class MemoryOffer(Protocol):
    """Asks the user whether to keep a line. False where it was not offered."""

    async def __call__(self, content: str, source: str) -> bool: ...


Finished = Callable[[Outcomes, Decision], Awaitable[None]]
"""Told about each command once it is over: recorded, answered and closed."""


REMEMBER: Final = "memory.remember"
"""The tool whose refusal becomes a question (ADR 0011, F15 §4.2)."""


def _read_from(provenance: Provenance) -> str:
    """Where a turn's content came from, as the user would name it.

    Reading the clipboard is also a tool's answer, and saying both would only
    make the useful one harder to find.
    """
    named = [source for source in provenance.untrusted_sources if source != str(Source.TOOL)]
    return ", ".join(named) or "a tool's answer"


Confirmed = Literal["none", "voice", "click", "typed", "denied"]
"""What the user did about a call, as `actions.confirmation` stores it."""


class Pipeline:
    """Runs one request at a time, from trigger to recorded outcome.

    Args:
        send: How to reach the shell.
        host: The plugin host; the only route to a tool.
        router: The rule router, built from the loaded manifests.
        guard: The Guard. Held here as well as in the host because the
            dictation route and the Brain both need the same instance -- two
            Guards would mean two sets of grants.
        connection: The encrypted database, or None to run without recording.
            None is for the benchmark and for a core started with no key; a
            turn that cannot be recorded still runs, and says so in the log.
        transcriber: Speech to text, or None when there is no model.
        speaker: Text to speech, or None when there is no voice.
        memory: What Scout remembers, or None where there is no store. The
            few most relevant lines go into the brain's prompt (F15 §4.3), as
            statements about the user rather than instructions (AC7).
        provider: The model, or None when no key is configured -- in which
            case anything the rule router does not match is answered with a
            sentence saying so, rather than failing silently. The agent loop is
            built per turn rather than held, because the tools it may call come
            from the mode, and a loop built once at start-up would keep the
            first turn's tool list forever.
        offer_memory: How a line is put to the user when the turn that wanted
            it saved had read something (ADR 0011). None offers nothing, and
            the refusal is all there is.
        typist: Where dictated text goes, instead of the `dictation` plugin.
            None is the normal case and the guarded one.
        session_id: The session row these commands belong to.
        finished: What to do once a command is over (F21, F23). It comes after the
            reply and after the orb is idle, so nothing it does is waited for.
    """

    def __init__(
        self,
        *,
        send: Sender,
        host: PluginHost,
        router: RuleRouter,
        guard: Guard,
        connection: Connection | None = None,
        transcriber: Transcriber | None = None,
        speaker: Speaker | None = None,
        provider: Provider | None = None,
        memory: Recollection | None = None,
        offer_memory: MemoryOffer | None = None,
        typist: Typist | None = None,
        session_id: str | None = None,
        started: Callable[[], None] | None = None,
        finished: Finished | None = None,
        busy: Callable[[bool], None] = lambda _busy: None,
        clock: Callable[[], float] = time.monotonic,
        settings: Callable[[], Settings] = Settings,
    ) -> None:
        self._send = send
        self._host = host
        self._router = router
        self._guard = guard
        self._connection = connection
        self._transcriber = transcriber
        self._speaker = speaker
        self._provider = provider
        self._memory = memory
        self._offer_memory = offer_memory
        self._typist = typist
        self._session_id = session_id
        self._started = started
        self._finished = finished
        self._busy = busy
        self._clock = clock
        self._settings = settings

        self._running: asyncio.Task[Outcomes] | None = None
        self._capture: Capture | None = None
        self._cancellation: Cancellation | None = None
        self._pending: dict[UUID, Pending] = {}
        self._timeline: Timeline | None = None
        """The clock of the turn being handled, while one is (T2.36)."""
        self._session_uuid: UUID | None = None
        self._shots: set[Path] = set()
        self._undoes: str | None = None
        """The action this turn is taking back, while it is one that does."""
        self._announced: dict[UUID, float] = {}
        """The calls the shell has been told are running, and since when."""
        self._calls = 0
        self._shown: OrbState = "idle"
        """The state the orb was last told."""
        self._saying: UUID | None = None
        """The command whose reply is being read, while one is."""
        self._spoke = False
        self._reasoning = False
        """Whether the model has the turn, which is what follows a tool then."""
        if speaker is not None:
            speaker.around = self._speaking

    # The three things the shell can start

    @property
    def host(self) -> PluginHost:
        """The loader, for whoever has to rebuild the rules after it changes."""
        return self._host

    def rules_changed(self, router: RuleRouter) -> None:
        """Replace the rule router, after plugins were approved or turned off.

        The router is built from the loaded manifests, so it is only correct
        for as long as that set does not change -- and from T2.6 it changes
        while Scout is running (F10 §4.2 and §4.5).
        """
        self._router = router

    def models_changed(self, provider: Provider | None, transcriber: Transcriber | None) -> None:
        """Think and transcribe with these from now on (F22 §4.7).

        A turn that is running ends here. It holds the provider it began with, so
        it would go on sending words where they are no longer to go, and a question
        about sharing the screen would name the new one while the old one was sent it.
        """
        if self._provider is not None or self._transcriber is not None:
            self.cancel(CancelledBy.SHELL)
        self._provider = provider
        self._transcriber = transcriber

    async def spoken(self, capture: Capture, *, dictation: bool = False) -> Outcomes:
        """Run one spoken request: capture, transcribe, route, act, reply."""
        self._capture = capture
        try:
            return await self._turn(self._from_speech(capture, dictation=dictation))
        finally:
            self._capture = None

    async def typed(self, text: str, session_id: UUID | None = None) -> Outcomes:
        """Run one typed request (F3). The same pipeline, minus the microphone."""
        if session_id is not None:
            self._session_uuid = session_id
        return await self._turn(self._from_text(text))

    def answer_confirmation(self, payload: m.ConfirmationAnsweredPayload) -> bool:
        """Deliver the shell's answer to whichever call is waiting for it.

        Returns False when nothing was delivered, which happens three ways.

        An id nothing is waiting on is a late answer to a confirmation that
        already timed out: not an error, and not allowed to run the action.

        A **yes** naming a kind the verdict does not accept is refused here, at
        the boundary (T2.52). T2.22 put the same check in `PluginHost`, where
        the call is made; this is the door the frame comes through, and the two
        read the same `guard.accepts`. The shell cannot produce such a frame --
        `mayAnswer` will not send one -- so it is either a bug or something
        else talking to the socket. The pending confirmation is **kept**: a
        rejected frame must not become a way to cancel a question the user is
        still being asked, which is what popping it first would have allowed.

        A **typed yes** whose text is not the word the panel asks for is
        refused the same way, and the question stays open too.

        A **no** is delivered whatever kind it names. A refusal is never the
        dangerous direction, and dropping it would leave the action waiting out
        its timeout, which is a worse answer to "no" than accepting it.
        """
        waiting = self._pending.get(payload.confirmation_id)
        if waiting is None or waiting.answered.done():
            log.warning("confirmation.unexpected", confirmation_id=str(payload.confirmation_id))
            return False

        allowed = accepts(waiting.verdict.confirmation)
        if payload.granted and payload.kind not in allowed:
            # The only record of the attempt: nothing is written to `actions`
            # until the call resolves, and this one is not resolving.
            log.warning(
                "confirmation.wrong_kind",
                confirmation_id=str(payload.confirmation_id),
                tool=f"{waiting.verdict.plugin}.{waiting.verdict.tool}",
                tier=waiting.verdict.tier.label,
                kind=payload.kind,
                accepts=" or ".join(allowed),
            )
            return False

        if payload.granted and payload.kind == "typed" and not typed_yes(payload.typed_text):
            # The text is not logged: it is something the user typed. Kept open
            # for the same reason as above, and because a slip in a text box is
            # not a decision.
            log.warning(
                "confirmation.wrong_text",
                confirmation_id=str(payload.confirmation_id),
                tool=f"{waiting.verdict.plugin}.{waiting.verdict.tool}",
            )
            return False

        del self._pending[payload.confirmation_id]
        waiting.answered.set_result(payload)
        return True

    async def activate_mode(self, mode: str | None) -> Outcomes:
        """`mode.activate` from the shell: start a mode, or stop the one that is on.

        It runs as a turn, through the same tool call the voice route makes.
        A click in the shell and "study mode" out loud reach `modes.start_mode`
        the same way, which is what keeps one of them from being the path that
        skips the Guard or the `actions` row.

        Recorded as the `panel` route since T2.43: it was `rule`, which made a
        button press and a spoken command the same row afterwards.
        """
        tool = START_TOOL if mode is not None else "stop_mode"
        said = f"{mode} mode" if mode is not None else "stop the mode"
        return await self.panel_action(
            MODES_PLUGIN,
            tool,
            {"name": mode} if mode is not None else {},
            said=said,
            risk_tier=1,
        )

    async def panel_action(
        self,
        plugin: str,
        tool: str,
        arguments: Mapping[str, Any],
        *,
        said: str,
        risk_tier: int = 0,
    ) -> Outcomes:
        """A click in one of Scout's screens, run as a turn (T2.43).

        Every button that acts -- the task panel's tick and cross, the mode
        buttons -- comes through here rather than calling the host directly.
        Calling the host directly did go through the Guard, but outside a turn:
        the pipeline arms the action observer for the length of one, so a click
        left no `commands` row, and with no command row there was nothing for an
        `actions` row to belong to. The one action a user takes with their own
        hand was the one that left no trace.

        Args:
            plugin: Which plugin's tool the button runs.
            tool: The tool.
            arguments: Its arguments, from the button rather than from words.
            said: What to write in `commands.transcript`. There is no
                transcript for a click and the column is NOT NULL, so it holds
                what the user did, in words, and the history reads as a history.
            risk_tier: What the manifest declares, for the log. The Guard reads
                the tier from the manifest itself; this is not a way to lower
                it.
        """
        decision = _clicked(plugin, tool, arguments, risk_tier)
        return await self._turn(self._from_decision(decision, said))

    async def undo(self, action_id: UUID) -> Outcomes:
        """Take an action back, because the user clicked Undo (F17 §4.6).

        What a tool keeps to undo with is a set of arguments for itself, so
        this is that tool's own call, made as a turn: the Guard decides, at the
        tool's own tier, and the call gets a row that names the one it took
        back. The first row is not touched (ADR 0013).

        Raises:
            CannotUndoError: It cannot be, and nothing was done.
        """
        return await self._turn(partial(self._take_back, action_id))

    async def _take_back(self, action_id: UUID) -> Outcomes:
        # Looked up inside the turn, once whatever ran before it has ended: two
        # clicks are two turns, and the second has to see what the first did.
        if self._connection is None:
            raise CannotUndoError("Nothing is being recorded, so nothing can be undone.")
        action = to_undo(self._connection, action_id)
        loaded = self._host.plugins.get(action.plugin_id)
        declared = None if loaded is None else loaded.manifest.tool(action.tool)
        if loaded is None or declared is None:
            raise CannotUndoError(
                f"The {action.plugin_id} plugin is not running, so nothing changed."
            )

        decision = _clicked(
            action.plugin_id, action.tool, action.undo_json or {}, int(declared.tier)
        )
        self._undoes = action.id
        try:
            outcomes = await self._from_decision(
                decision, f"panel: undo {action.plugin_id}.{action.tool}"
            )()
        finally:
            self._undoes = None
        if outcomes.status == "ok":
            await self._send(
                m.ActionFinished(
                    payload=m.ActionFinishedPayload(
                        action_id=action_id,
                        status="undone",
                        confirmation=action.confirmation,
                        undoable=False,
                        error=None,
                        duration_ms=outcomes.total_ms,
                    )
                )
            )
        return outcomes

    def stop_capture(self) -> None:
        """End the recording and keep what was said (the hotkey was released).

        Not a cancel: `capture.stop` means the user finished speaking, so the
        audio is transcribed and routed. Cancelling would throw it away, which
        is what Escape and "stop" do.
        """
        if self._capture is not None:
            self._capture.request_stop(StopReason.REQUESTED)

    def drop_capture(self) -> None:
        """End the recording and keep nothing, because the microphone was muted.

        Only the recording: a command that has already been heard goes on.
        """
        if self._capture is not None:
            self._capture.cancel()

    def cancel(self, source: CancelledBy = CancelledBy.SHELL) -> None:
        """Stop the running turn, if there is one (F1 §4)."""
        if self._capture is not None:
            self._capture.cancel()
        if self._cancellation is not None:
            self._cancellation.cancel(source)
        if self._running is not None and not self._running.done():
            self._running.cancel()

    # One turn

    async def _turn(self, work: Callable[[], Awaitable[Outcomes]]) -> Outcomes:
        """Run one request, cancelling whatever was running before it."""
        if self._running is not None and not self._running.done():
            # F1 §4: a new trigger cancels the old turn. Awaited so the old
            # turn's `command.finished` is sent before the new turn's frames.
            self.cancel(CancelledBy.NEW_TRIGGER)
            with suppress(asyncio.CancelledError):
                await self._running

        if self._speaker is not None:
            # What is being said may belong to no turn at all: the briefing (F4 AC2).
            self._speaker.interrupt()
        self._spoke = False
        if self._started is not None:
            self._started()
        self._cancellation = Cancellation()
        task = asyncio.ensure_future(work())
        self._running = task
        self._busy(True)
        try:
            return await task
        finally:
            # A newer turn may have taken over, and then Scout is still busy.
            if self._running is task:
                self._busy(False)

    def _from_speech(
        self, capture: Capture, *, dictation: bool
    ) -> Callable[[], Awaitable[Outcomes]]:
        async def run() -> Outcomes:
            timeline = Timeline()

            try:
                with timeline.measure(Stage.TRANSCRIBE):
                    async with self._following("listening", lambda: capture.level):
                        result = await capture.run()
                    await self._state("transcribing")
                    transcript = await self._transcribe(result)
            except MutedError:
                # F4: a muted microphone is not an error to report as a
                # failure. Nothing was recorded, so there is nothing to route.
                return await self._nothing("muted", timeline)
            except MicrophoneError as problem:
                # F1 AC8: in use by another application, or not there at all.
                log.warning("capture.no_microphone", problem=problem)
                await self._send(
                    m.Error(
                        payload=m.ErrorPayload(
                            code="mic_unavailable",
                            message="The microphone could not be opened. "
                            "Another application may be using it.",
                            command_id=None,
                            retryable=True,
                        )
                    )
                )
                return await self._nothing("mic_unavailable", timeline)

            if transcript is None or not transcript.text.strip():
                return await self._nothing(NOTHING_HEARD, timeline)

            if is_stop_word(transcript.text):
                # "stop" is not a command to route: it cancels (F1 §4).
                self.cancel(CancelledBy.SPOKEN)
                return await self._nothing("cancelled", timeline)

            return await self._route(
                transcript.text,
                timeline,
                dictation=dictation,
                stt_ms=int(transcript.stt_ms),
                transcript=transcript,
            )

        return run

    def _from_decision(self, decision: Decision, said: str) -> Callable[[], Awaitable[Outcomes]]:
        """A turn whose route is already decided: a click, or a mode button."""

        async def run() -> Outcomes:
            timeline = Timeline()
            return await self._route(
                said, timeline, dictation=False, stt_ms=None, decision=decision
            )

        return run

    def _from_text(self, text: str) -> Callable[[], Awaitable[Outcomes]]:
        async def run() -> Outcomes:
            timeline = Timeline()
            return await self._route(text, timeline, dictation=False, stt_ms=None)

        return run

    async def _transcribe(self, capture: CaptureResult) -> Transcript | None:
        """Transcribe, and destroy the audio whatever happens (T1.7)."""
        if self._transcriber is None:
            log.warning("transcribe.unavailable")
            return None
        language = engine_language(self._settings())
        return await transcribe_capture(capture, self._transcriber, language=language)

    # The three routes

    async def _route(
        self,
        text: str,
        timeline: Timeline,
        *,
        dictation: bool,
        stt_ms: int | None,
        transcript: Transcript | None = None,
        decision: Decision | None = None,
    ) -> Outcomes:
        """Decide the route, act on it, record it, and close the turn.

        Args:
            decision: Already decided, for a request that is not a sentence --
                the shell's `mode.activate` (T2.3). The router is skipped;
                everything after it is not.
        """
        command_id = uuid4()

        if transcript is not None:
            await self._send(
                m.TranscriptFinal(
                    payload=m.TranscriptFinalPayload(
                        session_id=self._session(),
                        command_id=command_id,
                        text=transcript.text,
                        language=transcript.language,
                        confidence=transcript.confidence,
                        stt_ms=stt_ms or 0,
                    )
                )
            )

        with timeline.measure(Stage.ROUTE):
            if decision is None:
                decision = (
                    Decision(route="dictation", reason="dictation mode")
                    if dictation
                    else self._router.route(text)
                )

        await self._send(
            m.CommandRouted(
                payload=m.CommandRoutedPayload(
                    command_id=command_id,
                    route=decision.route,
                    intent=decision.intent,
                    confidence=decision.confidence or None,
                )
            )
        )

        outcomes = Outcomes(
            command_id=command_id,
            transcript=text,
            route=decision.route,
            status="ok",
            total_ms=0,
        )

        # Written now, not at the end: `actions.command_id` is a foreign key,
        # and the actions happen in between.
        self._open_command(outcomes, decision, stt_ms=stt_ms)

        # Every tool call this turn makes is recorded through the host, which
        # is the one place both routes pass through.
        self._host.observer = partial(self._ended_call, command_id)
        self._host.starting = partial(self._starting_call, command_id)
        self._calls = 0
        # And the turn's clock, for the same reason the observer is here: the
        # confirmation wait happens several frames down and is the one part of
        # a turn that is not Scout being slow, so it is measured where it
        # happens rather than guessed at afterwards (T2.36).
        self._timeline = timeline

        try:
            if decision.route == "dictation":
                await self._dictate(text, outcomes, command_id)
            elif decision.route in ("rule", "panel"):
                # The same one-tool path: a click names its tool as exactly as
                # a matched phrase does, and the Guard sees the same call.
                await self._rule(decision, outcomes, command_id)
            else:
                await self._think(text, outcomes, command_id)
        except asyncio.CancelledError:
            outcomes.status = "cancelled"
            raise
        finally:
            self._host.observer = None
            self._host.starting = None
            self._reasoning = False
            self._announced.clear()
            self._timeline = None
            self._discard_shots()
            # The whole turn, wall clock, on every route. The sum of the
            # stages answered a different question: nothing measures the
            # model's calls, the tools or the reply, so a two-and-a-half
            # second brain turn was recorded as 1 ms -- the routing and
            # nothing else (T2.36).
            timeline.record(
                Stage.TOTAL_COMPLEX if decision.route == "llm" else Stage.TOTAL_SIMPLE,
                timeline.elapsed_ms,
            )
            outcomes.total_ms = int(timeline.elapsed_ms)
            outcomes.spoken = self._spoke
            self._close_command(outcomes)
            await self._finish(outcomes)
            if self._finished is not None:
                await self._finished(outcomes, decision)

        return outcomes

    async def _dictate(self, text: str, outcomes: Outcomes, command_id: UUID) -> None:
        """F5: clean the text up and type it. Still a tool call, still guarded."""
        if self._typist is not None:
            result = await self._typist(text)
        else:
            typed = await self._type_text(text, outcomes, command_id)
            if typed is None:
                # The turn is already settled: refused, denied, or there is no
                # dictation plugin to type with. `outcomes` says which.
                return
            result = typed

        outcomes.results.append(result)
        outcomes.status = "ok" if result.succeeded else "failed"
        outcomes.reply = result.message

    async def _type_text(self, text: str, outcomes: Outcomes, command_id: UUID) -> Result | None:
        """Type through the `dictation` plugin, asking if the Guard says to.

        The same three outcomes as the rule route, for the same reason: the
        Guard decides, and a confirmation it asks for is put to the user rather
        than answered here. Nothing is spoken on the way out -- dictation
        appears in the window the user was typing in, and a voice saying "typed
        that in" after every passage is noise, not feedback.
        """
        if DICTATION_PLUGIN not in self._host.plugins:
            outcomes.status = "failed"
            outcomes.reply = "Dictation needs the dictation plugin, which is not installed."
            return None

        arguments = {"text": text}
        verdict, result = await self._host.call(DICTATION_PLUGIN, DICTATION_TOOL, arguments)

        if verdict.outcome is Outcome.REFUSED:
            outcomes.status = "refused"
            outcomes.refusals.append(verdict.reason)
            outcomes.reply = verdict.reason
            await self._say(outcomes.reply, command_id)
            return None

        if verdict.outcome is Outcome.NEEDS_CONFIRMATION:
            answer = await self._ask(verdict, arguments, command_id)
            if answer is None or not answer.granted:
                outcomes.status = "refused"
                outcomes.reply = "Not done."
                await self._record_call(command_id, verdict, arguments, None, "denied")
                return None
            result = await self._host.call_confirmed(verdict, arguments, kind=str(answer.kind))

        return result

    async def _rule(self, decision: Decision, outcomes: Outcomes, command_id: UUID) -> None:
        """The rule route: one tool, no model, under 20 ms to decide."""
        if decision.plugin is None or decision.tool is None:
            outcomes.status = "failed"
            return

        verdict, result = await self._host.call(decision.plugin, decision.tool, decision.arguments)

        if verdict.outcome is Outcome.NEEDS_CONFIRMATION:
            answer = await self._ask(verdict, decision.arguments, command_id)
            if answer is None or not answer.granted:
                outcomes.status = "refused"
                outcomes.reply = "Not done."
                # The user said no, or nobody answered. The host never saw this
                # call run, so this is the one row the pipeline writes itself.
                await self._record_call(command_id, verdict, decision.arguments, None, "denied")
                return
            result = await self._host.call_confirmed(
                verdict, decision.arguments, kind=str(answer.kind)
            )

        if verdict.outcome is Outcome.REFUSED:
            outcomes.status = "refused"
            outcomes.refusals.append(verdict.reason)
            outcomes.reply = verdict.reason
            await self._say(outcomes.reply, command_id)
            return

        if result is not None:
            outcomes.results.append(result)
            outcomes.status = "ok" if result.succeeded else "failed"
            outcomes.reply = result.message
            await self._say(outcomes.reply, command_id)

    async def _think(self, text: str, outcomes: Outcomes, command_id: UUID) -> None:
        """The brain route: the loop owns the steps, this owns the confirmations."""
        if self._provider is None:
            outcomes.status = "failed"
            outcomes.reply = "No model is configured, so I can only do the commands I know."
            await self._say(outcomes.reply, command_id)
            return

        await self._state("thinking")
        self._reasoning = True
        manifests = [loaded.manifest for loaded in self._host.plugins.values()]
        tools = _within(tools_for(manifests), self._guard.allowed_tools)
        # The same list in both places, which is the point: the prompt says
        # what the model may ask for and the loop enforces it. Two lists would
        # mean a model told about a tool the loop then refuses.
        conversation = build(
            PromptInputs(
                request=text,
                mode=self._guard.mode or "assistant",
                humour=self._settings().humour,
                allowed_tools=tools,
                memories=() if self._memory is None else await self._memory.for_prompt(text),
            )
        )
        brain = AgentLoop(
            self._provider,
            self._host,
            tools,
            disclose=partial(self._disclose, command_id),
            refer=partial(self._refer, outcomes),
        )
        turn = Turn(request=text, conversation=conversation, provenance=Provenance())

        try:
            turn = await brain.run(turn)
            while turn.pending is not None:
                # The loop stopped to ask. The pipeline owns the asking, because
                # the loop has no connection to the shell -- and should not.
                pending, arguments = turn.pending, dict(turn.pending_arguments)
                answer = await self._ask(pending, arguments, command_id)
                granted = answer is not None and answer.granted
                if not granted:
                    # The loop ends the turn here and the host never sees the call,
                    # so this is the one row for this decision -- the same thing
                    # the rule and dictation routes do above (T2.39). A question
                    # nobody answered is recorded too: F7 says silence is not
                    # consent, and a refusal that left no trace cannot be audited.
                    await self._record_call(command_id, pending, arguments, None, "denied")
                turn = await brain.confirm(
                    turn, accepted=granted, kind="click" if answer is None else str(answer.kind)
                )

        except asyncio.CancelledError:
            # Esc while a step is asked about or run: say how far the task got,
            # in writing only, since the user wants quiet (F20 §4.8).
            if turn.progress:
                await self._send(
                    m.ReplyText(
                        payload=m.ReplyTextPayload(
                            command_id=command_id,
                            text=f"Stopped. {turn.how_far}",
                            spoken=False,
                        )
                    )
                )
            raise

        outcomes.steps = turn.steps
        outcomes.reply = turn.reply
        outcomes.status = _status_for(turn.ending)

        if turn.ending is Ending.ASKED:
            await self._send(
                m.ClarificationRequested(
                    payload=m.ClarificationRequestedPayload(
                        command_id=command_id, question=turn.reply
                    )
                )
            )
            return

        await self._say(outcomes.reply, command_id)

    # Confirmations, speech, state, recording

    async def _ask(
        self, verdict: Verdict, arguments: Mapping[str, Any], command_id: UUID
    ) -> m.ConfirmationAnsweredPayload | None:
        """Ask the shell, and wait. None means nobody answered in time."""
        confirmation_id = uuid4()
        answered: asyncio.Future[m.ConfirmationAnsweredPayload] = (
            asyncio.get_running_loop().create_future()
        )
        self._pending[confirmation_id] = Pending(
            confirmation_id=confirmation_id,
            verdict=verdict,
            arguments=dict(arguments),
            answered=answered,
        )

        await self._state("confirming")
        # ADR 0009, by way of T2.37: the panel's copy is masked exactly as the
        # audit row's is, from the same manifest flag and the same function.
        # Before this the panel was handed the call's own arguments, so a
        # dictated passage -- a password, a one-time code -- was shown in full
        # to whoever was in front of the screen.
        declared = self._declaration(verdict.plugin, verdict.tool)
        shown = mask_arguments(arguments, declared)
        loaded = self._host.plugins.get(verdict.plugin)
        # The question names the action, from the manifest. The Guard's reason
        # is the rule that made Scout ask, and on its own it reads the same for
        # every action there is. A disclosure is the core's own question, with
        # no manifest behind it, and its reason is already the whole of it.
        asked = verdict.reason if loaded is None else question(loaded.manifest, verdict.tool, shown)
        if verdict.site:
            asked = f"{asked.removesuffix('?')} on {verdict.site}?"
        await self._send(
            m.ConfirmationRequested(
                payload=m.ConfirmationRequestedPayload(
                    confirmation_id=confirmation_id,
                    command_id=command_id,
                    plugin_id=verdict.plugin,
                    tool=verdict.tool,
                    summary=asked,
                    risk_tier=int(verdict.tier),
                    accepts=_accepts_for(verdict.confirmation),
                    args_preview=_with_listed(shown, verdict),
                    untrusted=verdict.untrusted_turn,
                    reason=None if loaded is None else verdict.reason,
                )
            )
        )
        await self._draft(confirmation_id, verdict, arguments)

        waiting = (
            self._timeline.measure(Stage.CONFIRM) if self._timeline is not None else nullcontext()
        )
        try:
            with waiting:
                return await asyncio.wait_for(answered, CONFIRMATION_SECONDS)
        except TimeoutError:
            # Silence is not consent (F7). The call is dropped, not held.
            self._pending.pop(confirmation_id, None)
            log.info("confirmation.timeout", confirmation_id=str(confirmation_id))
            return None
        finally:
            if self._reasoning:
                await self._state("thinking")

    async def _draft(
        self, confirmation_id: UUID, verdict: Verdict, arguments: Mapping[str, Any]
    ) -> None:
        """Send the panel the whole draft, beside the masked preview (T2.38).

        Only for the two tools in `SHOWN_IN_FULL`, only while their question is
        open, and only to the shell: nothing here is logged or recorded. The
        audit row for the same call carries `***` in that argument's place and
        that stays true -- this message is read and dropped, which is why the
        payload names the confirmation it belongs to.
        """
        which = SHOWN_IN_FULL.get((verdict.plugin, verdict.tool))
        if which is None:
            return
        text = arguments.get(which)
        if not isinstance(text, str) or not text:
            return
        # `clipboard` is the default in the manifest as well: a draft with
        # nowhere named goes where it can be edited rather than into a window.
        # So does one with a line break in it, which the plugin will not type,
        # and the panel has to say where it is really going.
        typed = arguments.get("destination") == "window" and not presses_a_key(text.strip())
        destination: Literal["window", "clipboard", "page"] = "window" if typed else "clipboard"
        if verdict.plugin == BROWSER_PLUGIN:
            destination = "page"
        await self._send(
            m.DraftReady(
                payload=m.DraftReadyPayload(
                    confirmation_id=confirmation_id,
                    text=text,
                    destination=destination,
                )
            )
        )

    async def _refer(
        self,
        outcomes: Outcomes,
        verdict: Verdict,
        arguments: dict[str, object],
        provenance: Provenance,
    ) -> str | None:
        """Offer a memory the turn may not save itself (ADR 0011).

        Only `remember`, and once a turn. The line is shown with where it came
        from, and nothing is saved until the user says so: what decides is a
        click on the exact words, not the turn that read them.
        """
        content = arguments.get("content")
        if (
            self._offer_memory is None
            or outcomes.offered_memory
            or f"{verdict.plugin}.{verdict.tool}" != REMEMBER
            or not isinstance(content, str)
        ):
            return None
        if not await self._offer_memory(content, _read_from(provenance)):
            return None
        outcomes.offered_memory = True
        return "Not saved. The line is on the user's screen to decide; tell them so."

    async def _disclose(self, command_id: UUID, disclosure: Disclosure) -> Allowed | None:
        """Ask before content read off this machine is sent to the provider.

        `F12-explain-screen.md` §4.2: "before anything leaves the device, show
        a preview with what will be sent and to which provider". That is this
        method, and three things about it are deliberate:

        **A click or typed words, never a voice yes.** The Guard's T2 rule
        allows a spoken yes, and this does not: the thing being confirmed is a
        preview the user has to *read*, and "yes" to a sentence nobody looked
        at is not consent to send it (F12 §4.3).

        **Masking happens here, not in the plugin.** What goes in the prompt is
        exactly the text the preview showed -- if they were masked in different
        places they could differ, and the preview would be a different document
        from the one that was sent.

        **The audit row records the size and the destination, never the
        content** (F12 §4.8). The preview and the row are built from the same
        facts and are deliberately not the same dict.
        """
        masked = mask(disclosure.text) if self._settings().mask_sensitive else None
        shared = (masked.text if masked is not None else disclosure.text)[:MOST_SHARED]
        where = self._provider.name if self._provider is not None else "nowhere"
        picture = await _picture(disclosure.image)

        verdict = Verdict(
            outcome=Outcome.NEEDS_CONFIRMATION,
            tier=Tier.SENSITIVE,
            confirmation=Confirmation.CLICK_OR_TYPED,
            reason=_disclosure_question(disclosure, shared, picture, where),
            plugin=DISCLOSURE_PLUGIN,
            tool=str(disclosure.source),
            untrusted_turn=True,
        )
        recorded = {
            "to": where,
            "source": str(disclosure.source),
            "characters": len(shared),
            "masked": "off" if masked is None else masked.summary,
            # The size, never the pixels (`F12-explain-screen.md` §4.8). A row
            # that carried the image would put a copy of the screen in the
            # database, which is the one thing the cache folder's deletion is
            # there to prevent.
            "image_bytes": 0 if picture is None else picture.size,
        }
        shown = {**recorded, "preview": shared}
        if disclosure.image is not None:
            # The path, so the panel can show the user the picture they are
            # being asked about. Approving a picture nobody has seen is not
            # consent, and the file is still on disk until the request ends.
            shown["image"] = str(disclosure.image)

        answer = await self._ask(verdict, shown, command_id)
        granted = answer is not None and answer.granted
        await self._record_call(
            command_id,
            verdict,
            recorded,
            Result.ok("sent") if granted else None,
            str(answer.kind) if granted and answer is not None else "denied",
        )
        log.info(
            "disclosure.answered",
            source=str(disclosure.source),
            granted=granted,
            characters=len(shared),
            masked=0 if masked is None else masked.found,
            image_bytes=0 if picture is None else picture.size,
        )
        return Allowed(text=shared, image=picture) if granted else None

    async def _say(self, text: str, command_id: UUID) -> None:
        """Send a reply's text, and then speak it unless something says not to.

        In that order: a reply takes seconds to say, and the text is there to be
        read meanwhile (F4 §4.1).
        """
        if not text:
            return
        made = None if self._speaker is None else await self._speaker.prepare(text)
        await self._send(
            m.ReplyText(
                payload=m.ReplyTextPayload(
                    command_id=command_id, text=text, spoken=made is not None
                )
            )
        )
        if self._speaker is None or made is None:
            return
        self._saying = command_id
        try:
            self._spoke = await self._speaker.play(made) is not None or self._spoke
        finally:
            self._saying = None

    async def _state(self, state: OrbState, level: float | None = None) -> None:
        self._shown = state
        await self._send(
            m.StateChanged(
                payload=m.StateChangedPayload(state=state, session_id=self._session(), level=level)
            )
        )

    @asynccontextmanager
    async def _following(self, state: OrbState, read: Callable[[], float]) -> AsyncIterator[None]:
        """Show a state, and how loud it is, for as long as this is held."""

        async def tell(level: float) -> None:
            # A new command may already be showing something else.
            if self._shown == state:
                await self._state(state, level)

        await self._state(state)
        telling = asyncio.create_task(follow(read, tell))
        try:
            yield
        finally:
            telling.cancel()
            await asyncio.gather(telling, return_exceptions=True)

    @asynccontextmanager
    async def _speaking(self) -> AsyncIterator[None]:
        """What the shell is told around everything Scout says, whoever asked for it."""
        command_id, speaker = self._saying, self._speaker
        await self._playing(True, command_id)
        try:
            async with self._following("speaking", lambda: speaker.level if speaker else 0.0):
                yield
        finally:
            await self._playing(False, command_id)
            if self._shown == "speaking" and (self._running is None or self._running.done()):
                await self._state("idle")

    async def _playing(self, playing: bool, command_id: UUID | None) -> None:
        await self._send(
            m.TtsState(payload=m.TtsStatePayload(playing=playing, command_id=command_id))
        )

    async def _nothing(self, why: str, timeline: Timeline) -> Outcomes:
        """Close a turn that produced no command, without recording one."""
        await self._state("idle")
        return Outcomes(
            command_id=uuid4(),
            transcript="",
            route="none",
            status="cancelled" if why == "cancelled" else "ok",
            total_ms=int(timeline.elapsed_ms),
            reply=why,
        )

    def _keep_shot(self, result: Result | None) -> None:
        """Remember a screenshot so the end of the request can delete it."""
        if result is None:
            return
        path = result.data.get(SHOT)
        if isinstance(path, str) and path:
            self._shots.add(Path(path))

    def _discard_shots(self) -> None:
        """`F12-explain-screen.md` §4.4: deleted right after the request.

        The tool does not delete its own shot, because the preview the user
        looks at happens after the tool returns. The request ending is the
        moment nothing needs it any more, and that moment is here -- including
        when the turn failed or was cancelled.
        """
        for path in self._shots:
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)
        if self._shots:
            log.info("screen.cache_cleared", files=len(self._shots))
        self._shots.clear()

    async def _finish(self, outcomes: Outcomes) -> None:
        await self._send(
            m.CommandFinished(
                payload=m.CommandFinishedPayload(
                    command_id=outcomes.command_id,
                    status=outcomes.status,  # type: ignore[arg-type]
                    total_ms=outcomes.total_ms,
                    steps=min(outcomes.steps, 8),
                )
            )
        )
        await self._state("idle")

    def _open_command(self, outcomes: Outcomes, decision: Decision, *, stt_ms: int | None) -> None:
        """Open the `commands` row. A turn that cannot be recorded still runs."""
        if self._connection is None or self._session_id is None:
            return
        said = outcomes.transcript
        if outcomes.route == "dictation":
            # F5 §7: a dictated sentence is content, not an instruction. That it
            # happened and how long it was are kept; the words are not.
            said = f"dictated {len(said)} characters"
        record_command(
            self._connection,
            command_id=str(outcomes.command_id),
            session_id=self._session_id,
            transcript=said,
            route=outcomes.route,
            intent=decision.intent,
            # `06-data-model.md` allows four statuses and none of them means
            # "in progress", so the row opens as `failed` and is corrected when
            # the turn ends. That is not a placeholder: a command whose core
            # died halfway through did fail, and a row left saying `ok` because
            # nothing got round to updating it would be a lie in the one
            # direction that matters.
            status="failed",
            stt_ms=stt_ms,
        )
        record_message(
            self._connection,
            session_id=self._session_id,
            role="user",
            content=said,
        )

    def _close_command(self, outcomes: Outcomes) -> None:
        """Complete the row, and record what Scout said back."""
        if self._connection is None or self._session_id is None:
            return
        finish_command(
            self._connection,
            str(outcomes.command_id),
            status=outcomes.status,
            total_ms=outcomes.total_ms,
        )
        if outcomes.reply:
            record_message(
                self._connection,
                session_id=self._session_id,
                role="assistant",
                content=outcomes.reply,
            )

    async def _starting_call(
        self, command_id: UUID, verdict: Verdict, arguments: Mapping[str, Any], action_id: UUID
    ) -> None:
        await self._state("acting")
        await self._announce_call(command_id, verdict, arguments, action_id)

    async def _ended_call(  # noqa: PLR0917 - the host's `Observer`, plus the command
        self,
        command_id: UUID,
        verdict: Verdict,
        arguments: Mapping[str, Any],
        result: Result | None,
        confirmation: str,
        action_id: UUID | None = None,
    ) -> None:
        await self._record_call(command_id, verdict, arguments, result, confirmation, action_id)
        if self._reasoning:
            # The model decides what comes next, and until then nothing is being done.
            await self._state("thinking")

    async def _announce_call(
        self, command_id: UUID, verdict: Verdict, arguments: Mapping[str, Any], action_id: UUID
    ) -> None:
        """Tell the shell a tool is about to run (F17 §4.4).

        Only when there is a log: the live row and the stored one are the same
        row, and a panel showing one that will never be stored shows a lie.
        """
        if self._connection is None:
            return
        self._calls += 1
        self._announced[action_id] = self._clock()
        await self._send(
            m.ActionStarted(
                payload=m.ActionStartedPayload(
                    action_id=action_id,
                    command_id=command_id,
                    seq=self._calls,
                    plugin_id=verdict.plugin,
                    tool=verdict.tool,
                    args=mask_arguments(arguments, self._declaration(verdict.plugin, verdict.tool)),
                    risk_tier=int(verdict.tier),
                )
            )
        )

    async def _record_call(  # noqa: PLR0917 - the host's `Observer`, plus the command
        self,
        command_id: UUID,
        verdict: Verdict,
        arguments: Mapping[str, Any],
        result: Result | None,
        confirmation: str,
        action_id: UUID | None = None,
    ) -> None:
        """Append one action to the audit chain (T1.29), and tell the shell.

        Bound to a command id and handed to the plugin host for the length of
        the turn, so a call the *model* asked for is recorded exactly like one
        the router matched. The row is written before anything is sent: a
        shell that has gone away must not cost the log an entry.
        """
        self._keep_shot(result)
        if self._connection is None:
            return
        action_id = action_id or uuid4()
        status: Literal["ok", "failed", "refused"] = (
            "refused" if result is None else ("ok" if result.succeeded else "failed")
        )
        error = None if result is None or result.succeeded else result.code
        declaration = self._declaration(verdict.plugin, verdict.tool)
        record_action(
            self._connection,
            command_id=str(command_id),
            plugin_id=verdict.plugin,
            tool=verdict.tool,
            arguments=arguments,
            params=declaration,
            risk_tier=int(verdict.tier),
            # What actually happened, which is what `06-data-model.md` allows
            # here: none, voice, click, typed or denied. The Guard's
            # `Confirmation` says what was *required* ("voice_or_click"), and
            # writing that would record the rule rather than the event.
            confirmation=confirmation,
            status=status,
            error=error,
            undo=None if result is None else result.undo,
            undoes=self._undoes,
            action_id=str(action_id),
        )

        if action_id not in self._announced:
            # It never ran: refused, or the user said no.
            await self._announce_call(command_id, verdict, arguments, action_id)
        since = self._announced.pop(action_id)
        await self._send(
            m.ActionFinished(
                payload=m.ActionFinishedPayload(
                    action_id=action_id,
                    status=status,
                    confirmation=cast("Confirmed", confirmation),
                    undoable=result is not None and result.undoable and self._undoes is None,
                    error=error,
                    duration_ms=int((self._clock() - since) * 1000),
                )
            )
        )

    def _declaration(self, plugin: str, tool: str) -> Mapping[str, Any]:
        """The tool's declared parameters, which say what is sensitive."""
        loaded = self._host.plugins.get(plugin)
        if loaded is None:
            return {}
        declared = loaded.manifest.tool(tool)
        return {} if declared is None else declared.params

    def _session(self) -> UUID:
        if self._session_uuid is None:
            self._session_uuid = uuid4()
        return self._session_uuid


def _clicked(plugin: str, tool: str, arguments: Mapping[str, Any], risk_tier: int) -> Decision:
    """The route of a click, which names its tool and needs no matching."""
    return Decision(
        route="panel",
        intent=f"{plugin}.{tool}",
        tool=tool,
        plugin=plugin,
        arguments=dict(arguments),
        confidence=1.0,
        risk_tier=risk_tier,
        reason="the user clicked it",
    )


async def _picture(path: Path | None) -> Image | None:
    """Read a screenshot into memory, before the user is asked about it (T2.29).

    Before, for two reasons. The question names the size, and a size is read
    off the file. And the file is deleted when the request ends, which can
    happen while a provider call is still in flight -- a path in a conversation
    would be a path to nothing by the second call.

    A file that is not there is not an error here: the shot may have been
    cleaned up by a request that ended early, and the honest answer is a
    disclosure with no picture in it rather than a crash in the middle of a
    confirmation.
    """
    if path is None:
        return None
    try:
        data = await asyncio.to_thread(path.read_bytes)
    except OSError as error:
        log.warning("disclosure.image_unreadable", error=error)
        return None
    return Image(media_type=MEDIA_TYPES.get(path.suffix.lower(), "image/png"), data=data)


def _disclosure_question(
    disclosure: Disclosure, shared: str, picture: Image | None, where: str
) -> str:
    """The one line the user answers, which has to name what is going.

    `F12-explain-screen.md` §4.2 wants the destination and the size in the
    question itself. With a picture there are two things to name, and the
    wording says both rather than counting the picture as characters -- "send
    0 characters" is what a screenshot looked like before T2.29.
    """
    kilobytes = 0 if picture is None else max(1, round(picture.size / 1024))
    if picture is not None and shared:
        return (
            f"Send a {kilobytes} KB picture of {disclosure.label} "
            f"and {len(shared)} characters to {where}?"
        )
    if picture is not None:
        return f"Send a {kilobytes} KB picture of {disclosure.label} to {where}?"
    return f"Send {len(shared)} characters from {disclosure.label} to {where}?"


def _with_listed(shown: dict[str, object], verdict: Verdict) -> dict[str, object]:
    """The preview, with where a browser step acts and what a form would send."""
    listed = dict(shown)
    if verdict.site:
        listed["site"] = verdict.site
    for name, value in verdict.listed:
        key = f"field: {name or '(no label)'}"
        while key in listed:
            key = f"{key} (again)"
        listed[key] = value or "(empty)"
    return listed


def _within(
    tools: tuple[ToolSchema, ...], allowed: frozenset[str] | None
) -> tuple[ToolSchema, ...]:
    """The tools the active mode leaves, as the model is told about them.

    The Guard holds the same list and refuses anything outside it, so this is
    not the control -- it is what keeps the model from being offered a tool
    that would then be refused, which reads to a user as Scout breaking.
    `modes` itself is never filtered out: see `Guard._mode_allows`.
    """
    if allowed is None:
        return tools
    return tuple(
        tool for tool in tools if tool.name in allowed or tool.name.startswith(f"{MODES_PLUGIN}.")
    )


def _status_for(ending: Ending) -> str:
    """One of `command.finished`'s four statuses, from the loop's ending."""
    if ending is Ending.ANSWERED or ending is Ending.ASKED:
        return "ok"
    if ending is Ending.CANCELLED:
        return "cancelled"
    if ending is Ending.NEEDS_CONFIRMATION:
        return "refused"
    return "failed"


def _accepts_for(confirmation: Confirmation) -> list[ConfirmationKind]:
    """What the panel's buttons may be, from the Guard's own mapping.

    `05-ipc-protocol.md` says the shell shows exactly what `accepts` names, and
    the core refuses an answer of any other kind (`PluginHost.call_confirmed`,
    T2.22). Both read `guard.accepts`, so the buttons the user is shown and the
    answers the core will take are the same list rather than two copies of it.
    """
    allowed = accepts(confirmation)
    if allowed:
        return [cast("ConfirmationKind", kind) for kind in allowed]
    # Every verdict that asks accepts something; T4 is refused before this. A
    # panel for anything else is a bug, and one button is the least it can do.
    return ["click"]
