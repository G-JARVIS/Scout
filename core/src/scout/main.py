"""Entry point for the core service.

It resolves Scout's paths, reads the settings file, starts the event bus, the
IPC server and the pipeline, and then serves the shell until it is asked to
stop.

Building is all it does. Which plugins are loaded, which engine transcribes,
which provider answers -- those are decisions this file makes once, at start-up,
from the settings; what happens to a request afterwards belongs to
`scout.pipeline`, and nothing here reaches into a turn.

The core is started **by the shell**, as a sidecar, with the IPC token in its
environment (`05-ipc-protocol.md` §2). Started by hand it has no token and
refuses to listen, which is deliberate: a core that accepted connections
without one would be a core any web page could drive. ``--health`` is the way
to check an installation without a shell, and ``--verify-audit`` the way to
check that nothing has rewritten the audit log.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import getpass
import importlib
import platform
import signal
import sys
import time
from asyncio import AbstractEventLoop
from collections.abc import Callable, Coroutine, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from pydantic import ValidationError

from scout import __version__, models, offline, preferences, remote, setup
from scout.audio import Capture, CaptureLimits, MicrophoneSource, SileroVad, VadError
from scout.audio.hands_free import HandsFree
from scout.audio.meter import measure
from scout.autostart import SHELL_EXE, TASK_NAME, Autostart, AutostartError, State
from scout.brain import KINDS, Provider, ProviderError, ensure_provider, provider_for
from scout.brain.configure import budget_in_force, is_local
from scout.briefing import Briefing
from scout.bus import EventBus
from scout.cancel import CancelledBy
from scout.capabilities.apps import WindowsApps
from scout.capabilities.clipboard import WindowsClipboard
from scout.capabilities.files import GrantedFolders, WindowsFileChanges, WindowsFiles
from scout.capabilities.keyboard import WindowsKeyboard
from scout.capabilities.screen import WindowsScreen
from scout.capabilities.system import WindowsAudio, WindowsDisplay, WindowsMedia, WindowsPower
from scout.capabilities.tasks import StoredTasks
from scout.capabilities.web import WindowsBrowser
from scout.config import (
    ConfigError,
    SecretStoreError,
    Settings,
    app_paths,
    delete_secret,
    load_settings,
    save_settings,
    secret_exists,
    secret_ref_for,
    with_setting,
    write_secret,
)
from scout.guard import Guard
from scout.ipc import Frame, IpcServer, TokenMissingError
from scout.ipc import messages as m
from scout.ipc.messages import (
    ActionUndo,
    BriefingDismissed,
    Cancel,
    CaptureStart,
    CaptureStop,
    CommandSubmit,
    ConfirmationAnswered,
    Hello,
    MemoriesForgetRecent,
    MemoriesForgetRecentPayload,
    MemoriesListed,
    MemoriesListedPayload,
    MemoriesUpdated,
    MemoriesUpdatedPayload,
    MemoryApproved,
    MemoryApprovedPayload,
    MemoryProposed,
    MemoryProposedPayload,
    MemoryRow,
    MicMute,
    ModeActivate,
    Ping,
    PluginPermissionAnswered,
    PluginPermissionRequested,
    PluginPermissionRequestedPayload,
    PluginRow,
    PluginsListed,
    PluginsListedPayload,
    PluginsRemove,
    PluginsRescan,
    PluginsSetEnabled,
    PluginStateChanged,
    PluginStateChangedPayload,
    PluginTool,
    Pong,
    TaskRow,
    TasksListed,
    TasksListedPayload,
    TasksUpdated,
    TasksUpdatedPayload,
)
from scout.log import close_log_file, configure_logging, get_logger
from scout.memory import AN_HOUR, FastEmbedder, Keeper, Kind, Proposal
from scout.memory import FOLDER as EMBEDDER_FOLDER
from scout.memory.notice import Noticer
from scout.modes import MAX_TIER, ModeError, ModeRunner
from scout.modes.edit import OWN, delete_mode, save_mode
from scout.pipeline import REMEMBER, Outcomes, Pipeline
from scout.plugins import PluginHost, PluginRegistry, PluginState
from scout.plugins.manifest import ToolDeclaration
from scout.router import Decision, RuleRouter
from scout.scheduler import Reminders
from scout.sdk import Capabilities
from scout.store import (
    ERASE_CONFIRMATION,
    Connection,
    DatabaseError,
    RetentionJob,
    Store,
    delete_all,
    empty_cache,
    erase_files,
    erase_keys,
    erase_talk_since,
    export_all,
    open_store,
)
from scout.store.action_log import (
    CannotUndoError,
    LogFilter,
    LogQueryError,
    check_log,
    read_page,
)
from scout.store.connection import StoreError
from scout.store.models import Task
from scout.store.records import start_session, verify_chain
from scout.store.usage import UsageFilter, count_command, count_what_is_kept, read_usage
from scout.stt import Transcriber, TranscriptionError, transcriber_for
from scout.suggest import Suggestions
from scout.tts import MAX_SENTENCES, PiperTts, Speaker, SpeechError
from scout.tts.chime import DONE, WAKE, Chimes
from scout.when import today_in

__all__ = ["main", "run"]

log = get_logger(__name__)


async def main(argv: Sequence[str] | None = None) -> int:
    """Start the core and serve the shell.

    Args:
        argv: Command-line arguments, for tests.

    Returns:
        ``0`` on a clean start and shutdown, ``1`` when ``--verify-audit``
        found a broken link, ``2`` when there is no token to serve with.
    """
    options = _parse(argv)

    paths = app_paths()
    paths.create()
    configure_logging(log_dir=paths.logs_dir)
    settings = load_settings(paths.config_file)

    # `scout keys ...` and `scout autostart ...` are answered before the bus,
    # the store and the IPC server: they are commands the user runs in a
    # terminal, not a core that serves a shell.
    done = await _subcommand(options, settings, paths.config_file)
    if done is not None:
        return done

    async with EventBus() as bus:
        log.info(
            "core.health",
            version=__version__,
            python=platform.python_version(),
            status="ok",
            bus=bus.is_running,
            language=settings.language,
            config_present=paths.config_file.is_file(),
        )
        if options.health:
            return 0
        if options.verify_audit:
            return _verify_audit()

        # Any screenshot still on disk belongs to a request that never
        # finished; `06-data-model.md` §1 says the cache is emptied on start.
        empty_cache(paths.cache_dir)

        # The setting travels in `config.toml` and the Task Scheduler entry does
        # not, so a machine restored from a backup has the setting and no entry.
        # Checked on every start, and never allowed to stop one.
        await _reconcile_autostart(settings)

        session = _Session(bus)
        try:
            session.server = IpcServer(
                session.handle, offline=lambda: session.offline, muted=lambda: session.muted
            )
        except TokenMissingError as error:
            # Checked before the database is opened, because a core nobody can
            # talk to should not be unlocking the user's data -- and because
            # the person running it by hand gets this answer either way. Not a
            # crash and not a silent fallback: the shell starts the core.
            log.warning("core.no_token", problem=error)
            return 2

        with open_store() as connection:
            session.build(settings, connection)
            retention = RetentionJob(connection, logs_dir=paths.logs_dir, data_dir=paths.data_dir)
            await retention.start()
            # In this order, so that a shell which connects at once is told
            # about plugins that have been looked for.
            await session.start()
            await session.server.start()
            try:
                await _until_stopped(session.stopped)
            finally:
                await retention.stop()
                await session.close()
                await session.server.stop()
        if session.erased:
            # Nothing has the files open any more. The shell starts a new core
            # when this one goes, and that is a first start.
            close_log_file()
            erase_files(paths, database_closed=True)
    return 0


async def _subcommand(
    options: argparse.Namespace, settings: Settings, config_file: Path
) -> int | None:
    """The exit code if this invocation was a terminal command, else None."""
    command = getattr(options, "command", None)
    if command == "autostart":
        return await _autostart(options.action, settings, config_file)
    if command == "keys":
        if options.action == "status":
            return _keys_status()
        return _keys(options.action, options.provider, from_stdin=getattr(options, "stdin", False))
    return None


async def _autostart(action: str, settings: Settings, config_file: Path) -> int:
    """`scout autostart on|off|status`.

    The setting and the Task Scheduler entry are written together, because a
    user who turns this on in a terminal and finds it off in the settings
    screen has been lied to by one of them.
    """
    shell = _shell()
    entry = Autostart(executable=shell)
    if action == "status":
        state = await entry.state()
        sys.stdout.write(
            f"start at login: {state.value} (setting: "
            f"{'on' if settings.start_at_login else 'off'})\n"
            f"  runs: {shell or 'nothing, because no installed Scout was found'}\n"
        )
        return 0 if state is not State.UNSUPPORTED else 1

    wanted = action == "on"
    try:
        state = await entry.apply(wanted=wanted)
    except AutostartError as error:
        sys.stdout.write(f"Windows refused: {error}\n")
        return 1

    if state is State.UNSUPPORTED:
        sys.stdout.write(
            "Starting at login needs an installed Scout and Windows' task scheduler.\n"
        )
        return 1

    save_settings(config_file, with_setting(settings, start_at_login=wanted))
    sys.stdout.write(
        f"Scout will {'start' if wanted else 'not start'} when you sign in "
        f"(Task Scheduler entry {TASK_NAME!r}, {state.value}, no administrator rights).\n"
    )
    return 0


async def _reconcile_autostart(settings: Settings) -> None:
    """Make Windows agree with `settings.start_at_login`, quietly (T2.40)."""
    try:
        state = await Autostart(executable=_shell()).apply(wanted=settings.start_at_login)
    except AutostartError as error:
        # Logged, not raised: Scout is already running, so the only thing lost
        # is the next start, and a core that refused to come up because of it
        # would lose this one too.
        log.warning("autostart.not_applied", problem=error)
        return
    log.info("autostart.checked", state=state.value, wanted=settings.start_at_login)


def _shell() -> Path | None:
    """What Windows should start at login: the installed shell, if there is one.

    The shell and never this process. The core is a sidecar that is handed its
    token by the shell (`05-ipc-protocol.md` §2), so one that Windows started
    would find no token and exit. The installer puts the core in `core\\`, one
    folder below the shell.

    None in a checkout, where there is no installed shell to start.
    """
    if not getattr(sys, "frozen", False):
        return None
    shell = Path(sys.executable).resolve().parent.parent / SHELL_EXE
    return shell if shell.is_file() else None


def _verify_audit() -> int:
    """Check the audit chain and print what it found.

    Printed rather than only logged: this is a command the user runs to get an
    answer, and an answer that only appears in a log file is not one. The exit
    status is what a script would read -- 0 for an intact log, 1 for one that
    has been altered.
    """
    with open_store() as connection:
        broken = verify_chain(connection)
        total = connection.execute("SELECT count(*) FROM actions").fetchone()[0]

    if not broken:
        sys.stdout.write(f"audit log intact: {total} actions, every link checked\n")
        return 0

    sys.stdout.write(f"audit log ALTERED: {len(broken)} broken link(s) in {total} actions\n")
    for link in broken:
        where = f"action {link.action_id} (seq {link.seq})" if link.action_id else "the log"
        sys.stdout.write(f"  {where}: {link.problem}\n")
    return 1


class _Session:
    """What the core does with each frame the shell sends.

    One place, so that there is exactly one route from something the shell
    asked for to something the core does. Every frame that starts work hands
    off to the pipeline, which is the only thing that knows the order the
    stages go in -- and every tool call it makes goes through the Guard.
    """

    def __init__(self, bus: EventBus) -> None:
        self.bus = bus
        self.server: IpcServer | None = None
        self.pipeline: Pipeline | None = None
        self.modes: ModeRunner | None = None
        self._guard: Guard | None = None
        self._noticer = Noticer()
        self.plugins: PluginRegistry | None = None
        self.memory: Keeper | None = None
        #: Which plugin each outstanding approval request is about (F10 §4.3).
        self._asked: dict[UUID, str] = {}
        self.host: PluginHost | None = None
        self.tasks: StoredTasks | None = None
        self.reminders: Reminders | None = None
        self.speaker: Speaker | None = None
        self.chimes = Chimes(self._chime_wanted)
        self._muted = False
        self._dictation = False
        #: The wake word (F1). It opens nothing until `start`, and only if it is on.
        self.wake = HandsFree(heard=self._woken, changed=self._wake_changed)
        self._settings: Settings | None = None
        self._turns: set[asyncio.Task[object]] = set()
        self._metering: asyncio.Task[None] | None = None
        self.briefing: Briefing | None = None
        self._briefed = False
        #: Held for the setup screens, which read all three stores (T2.41).
        self._connection: Connection | None = None
        self._config_file: Path | None = None
        #: Where the user's files may be reached (F19). Not on any plugin's `ctx`.
        self._folders: GrantedFolders | None = None
        self._downloading = False
        #: What thinks and what transcribes, kept to say which they are (F22).
        self._provider: Provider | None = None
        self._transcriber: Transcriber | None = None
        self.suggestions: Suggestions | None = None
        #: What the signed file on the website says, if there is one (T3.19).
        self._remote = remote.from_environment()
        #: Set when the core should stop by itself.
        self.stopped = asyncio.Event()
        #: The rows are gone, and the files are to go once nothing has them open.
        self.erased = False

    def build(self, settings: Settings, connection: Connection) -> None:
        """Assemble the pipeline from the settings. Called once, at start-up.

        Every piece is optional on purpose. A machine with no speech model, no
        voice or no provider key still runs: the pipeline says what it cannot
        do rather than failing to start, because a core that refuses to come up
        is a core the shell reports as crashed.
        """
        self._settings = settings
        count_what_is_kept(connection, settings.timezone)
        paths = app_paths()
        self._connection = connection
        self._config_file = paths.config_file

        guard = Guard()
        self._guard = guard
        self._folders = GrantedFolders(settings.file_folders, private=(paths.roaming, paths.local))
        host = PluginHost(guard, _capabilities(paths.cache_dir, self._folders))
        # Nothing is loaded by constructing this: `start()` discovers, and a
        # plugin the user has not approved stays pending (F10 §4.2, T2.6).
        self.plugins = PluginRegistry(
            host,
            connection,
            shipped=_shipped_plugins(),
            user=paths.plugins_dir,
            changed=self._rules_changed,
            built_with=_built_with(),
        )
        self.plugins.block(self._remote.blocked)

        # A mode's timer is a reminder like any other, so both go through one
        # scheduler (T2.16).
        self.reminders = Reminders(connection, send=self._deliver)
        # The one capability that needs the host: a mode runs other plugins'
        # tools, so it cannot be built before them (T2.3).
        self.modes = ModeRunner(
            host,
            guard,
            connection=connection,
            send=self._send,
            reminders=self.reminders,
            zone=settings.timezone,
        )
        # The other one that needs the store: a task is a row, and a plugin
        # reaches it through the `tasks` scope rather than opening the database
        # (T2.15).
        self.tasks = StoredTasks(connection, zone=settings.timezone, changed=self._task_changed)
        # F16: it reads the same task store a plugin would, and nothing else.
        self.briefing = Briefing(self.tasks, mode=settings.briefing)
        # F15. The embedder is lazy: the model is 130 MB and most starts never
        # touch a memory, so it is loaded on the first one that does.
        self.memory = Keeper(
            connection,
            embedder=FastEmbedder(folder=paths.models_dir / EMBEDDER_FOLDER),
            changed=self._announce_memories,
        )
        self.host = host
        host.capabilities = replace(
            host.capabilities, modes=self.modes, tasks=self.tasks, memory=self.memory
        )

        self.speaker = _speaker(self._in_force)
        self._use_voice()
        provider = self._provider = _provider(settings, connection)
        self._transcriber = _transcriber(settings)
        self.pipeline = Pipeline(
            send=self._send,
            host=host,
            # Two sources, composed here: the phrases the plugins declare, and
            # the trigger phrases the user wrote on their modes.
            router=RuleRouter([*host.rules, *self.modes.rules()]),
            guard=guard,
            connection=connection,
            transcriber=self._transcriber,
            speaker=self.speaker,
            provider=provider,
            memory=self.memory,
            offer_memory=self._offer_memory,
            session_id=start_session(connection, channel="voice"),
            started=self._started,
            finished=self._finished,
            busy=self.wake.set_busy,
            settings=self._in_force,
        )
        self.suggestions = Suggestions(
            connection,
            host=host,
            guard=guard,
            send=self._send,
            wanted=self._offers_wanted,
            modes=self.modes.names,
        )
        log.info(
            "core.built",
            plugins=len(host.plugins),
            tools=len(host.rules),
            modes=len(self.modes.names()),
            provider=None if provider is None else provider.name,
        )

    def _in_force(self) -> Settings:
        """The settings now, for what reads them each time it is used."""
        return self._settings or Settings()

    def _use_voice(self) -> None:
        """Speak, or not, and as much of a reply as the settings say (F4)."""
        if self.speaker is None:
            return
        settings = self._in_force()
        self.speaker.sentences = 1 if settings.reply_length == "short" else MAX_SENTENCES
        if self.speaker.enabled != settings.spoken_replies:
            self.speaker.set_enabled(settings.spoken_replies)

    @property
    def offline(self) -> bool:
        return self._settings is not None and self._settings.offline

    @property
    def muted(self) -> bool:
        return self._muted

    async def start(self) -> None:
        """What has to happen before the first frame, not at build time.

        Reminders are read back from the table (F14 §4.5) and the plugin
        folders are looked at (F10 §4.2). Nothing is sent, because the shell
        has not connected and a frame with nobody to read it is dropped: what
        was found here is said in `_send_state`, when it has.
        """
        if self.reminders is not None:
            await self.reminders.start()
        if self.plugins is not None:
            self.plugins.discover()
        if self._settings is not None:
            # Beside the rest: loading the models takes longer than a start should.
            self._start(self.wake.apply(self._settings))

    async def _send_state(self) -> None:
        """What a shell that just connected has to be told (T2.56).

        The lists go out on every connection, because a shell that restarted
        has none of them. A missed reminder goes out once: the user who was
        told does not need telling again because a window did. It comes after
        the tasks, since the panel it opens is the one that shows them.
        """
        await self._announce_settings()
        await self._announce_provider()
        await self._announce_suggestions()
        await self._announce_microphone()
        await self._announce_tasks()
        await self._announce_plugins()
        await self._announce_memories()
        await self._announce_modes()
        if self.reminders is not None:
            await self.reminders.deliver_missed()

    async def _panel_frame(self, frame: Frame) -> bool:
        """What a panel click asks for. True if this frame was one of those.

        Together rather than as a branch of `handle` each, because they are one
        thing: a click the user made in a screen, not a request Scout routed.
        The plugin ones are the only way into the registry (F10 §5), and no
        tool reaches any of them (F10 §6).
        """
        if isinstance(frame, PluginPermissionAnswered):
            await self._answer_permissions(
                frame.payload.request_id,
                granted=frame.payload.granted,
                scopes=frame.payload.permissions,
            )
        elif isinstance(frame, PluginsRescan):
            await self._rescan()
        elif isinstance(frame, PluginsSetEnabled):
            await self._set_plugin_enabled(frame.payload.plugin_id, enabled=frame.payload.enabled)
        elif isinstance(frame, PluginsRemove):
            await self._remove_plugin(frame.payload.plugin_id)
        elif isinstance(frame, TasksUpdated):
            # F14 §5: the panel's tick and cross, which go through the `tasks`
            # tool and therefore through the Guard like anything else.
            self._start(self._update_task(frame.payload))
        elif isinstance(frame, MemoryApproved):
            self._start(self._answer_proposal(frame.payload))
        elif isinstance(frame, MemoriesUpdated):
            self._start(self._update_memory(frame.payload))
        elif isinstance(frame, MemoriesForgetRecent):
            self._start(self._forget_recent(frame.payload))
        elif isinstance(frame, ActionUndo):
            self._start(self._undo(frame))
        elif isinstance(frame, m.SuggestionAnswered):
            if self.suggestions is not None and self.pipeline is not None:
                self._start(
                    self.suggestions.answer(
                        frame.payload.suggestion_id,
                        accepted=frame.payload.accepted,
                        pipeline=self.pipeline,
                    )
                )
        else:
            return await self._mode_frame(frame)
        return True

    async def _answer_proposal(self, payload: MemoryApprovedPayload) -> None:
        """The answer to "shall I remember that?" (F15 §4.2).

        A no saves nothing and says nothing: the proposal is dropped, which is
        what the user asked for. A yes writes the row the user read, not a
        re-interpretation of it.
        """
        if self.memory is None:
            return
        proposal_id = str(payload.proposal_id)
        if not payload.approved:
            self.memory.decline(proposal_id)
            return
        remembered = await self.memory.approve(proposal_id)
        if remembered is None:
            log.info("memory.proposal_unknown")
            return
        await self._announce_memories()

    async def _update_memory(self, payload: MemoriesUpdatedPayload) -> None:
        """Edit, pin or forget, from the panel (F15 §5).

        Forgetting goes through the `memory` plugin's own tool, so a click is
        in the audit chain beside a spoken "forget that" (T2.43). Editing and
        pinning do not: there is no tool for them, deliberately, because there
        is nothing the brain may do to a memory except read it.
        """
        if self.memory is None:
            return
        memory_id = str(payload.memory_id)
        if payload.op == "forget":
            if self.pipeline is not None:
                await self.pipeline.panel_action(
                    "memory",
                    "forget",
                    {"what": memory_id},
                    said="panel: forget a memory",
                    risk_tier=1,
                )
        elif payload.op == "edit":
            if payload.content is None:
                log.info("memory.edit_without_content")
                return
            await self.memory.edit(memory_id, payload.content)
        else:
            await self.memory.pin(memory_id, pinned=payload.op == "pin")
        await self._announce_memories()

    async def _forget_recent(self, payload: MemoriesForgetRecentPayload) -> None:
        """ "Forget the last hour", as a button (F15 §4.5).

        Through the same tool the spoken phrase reaches, for the same reason:
        a delete the user cannot find afterwards in the log is a delete nobody
        can check.
        """
        if self.pipeline is None:
            return
        await self.pipeline.panel_action(
            "memory",
            "forget",
            {"what": "the last hour"},
            said=f"panel: forget the last {payload.minutes} minutes",
            risk_tier=1,
        )
        await self._announce_memories()

    async def _undo(self, frame: ActionUndo) -> None:
        """Take an action back, from the action log (F17 §4.6)."""
        if self.pipeline is None:
            return
        try:
            await self.pipeline.undo(frame.payload.action_id)
        except CannotUndoError as error:
            await self._refuse(frame, "not_undoable", str(error))

    async def _refuse(
        self, frame: Frame, code: Literal["not_undoable", "bad_query"], message: str
    ) -> None:
        """Say why something a panel asked for was not done, naming the frame."""
        await self._send(
            m.Error(
                corr_id=frame.id,
                payload=m.ErrorPayload(
                    code=code, message=message, command_id=None, retryable=False
                ),
            )
        )

    async def _announce_memories(self) -> None:
        """Send the whole set, so the panel never has to ask (F15 §7)."""
        if self.memory is None:
            return
        rows = await self.memory.listed()
        await self._send(
            MemoriesListed(
                payload=MemoriesListedPayload(
                    memories=[
                        MemoryRow(
                            memory_id=UUID(row.id),
                            content=row.content,
                            kind=row.kind,
                            importance=row.importance,
                            pinned=row.pinned,
                            created_at=row.created_at.isoformat(),
                        )
                        for row in rows
                    ]
                )
            )
        )

    async def _offer_memory(self, content: str, source: str) -> bool:
        """The pipeline's way in: whether the user was asked."""
        return await self.propose_memory(content, source=source) is not None

    async def propose_memory(
        self, content: str, *, kind: Kind = "fact", source: str | None = None
    ) -> Proposal | None:
        """Offer to remember a line, and save nothing until the user agrees.

        F15 §4.2's second path in: "a proposal Scout makes at the end of a turn
        that the user approves". This is the core's side of it -- the proposal
        is held, the shell is told, and `memory.approved` decides. What is
        worth proposing is `scout.memory.notice`'s to say (§4.8).

        Returns:
            The proposal, or None where the line may not be saved at all --
            a credential, or nothing at all -- in which case no question is
            asked, because Scout must not ask a question whose yes it would
            have to refuse.
        """
        if self.memory is None:
            return None
        proposal = self.memory.propose(content, kind=kind, source=source)
        if proposal is None:
            return None
        await self._send(
            MemoryProposed(
                payload=MemoryProposedPayload(
                    proposal_id=UUID(proposal.id),
                    content=proposal.content,
                    kind=proposal.kind,
                    source=proposal.source,
                )
            )
        )
        return proposal

    async def _rescan(self) -> None:
        """Look at the folders again and tell the shell what is there."""
        if self.plugins is None:
            return
        self.plugins.discover()
        await self._announce_plugins()

    async def _announce_plugins(self) -> None:
        """Send the plugins last found, and ask about each one that is waiting."""
        if self.plugins is None:
            return
        listed = self.plugins.listed
        await self._send_plugins(listed)
        for row in listed:
            if row.state == "pending" and row.permissions:
                await self._ask_about(row)

    async def _send_plugins(self, listed: list[PluginState]) -> None:
        await self._send(
            PluginsListed(
                payload=PluginsListedPayload(
                    plugins=[
                        PluginRow(
                            plugin_id=row.id,
                            name=row.name,
                            version=row.version,
                            source=row.source,
                            state=row.state,
                            permissions=row.permissions,
                            permission_words=row.words,
                            tools=row.tools,
                            declared=_plugin_tools(row),
                            problem=row.problem,
                        )
                        for row in listed
                    ]
                )
            )
        )

    async def _task_changed(self, task: Task) -> None:
        """A task was added, completed or cancelled."""
        if self.reminders is not None:
            if task.status == "open":
                self.reminders.schedule(task)
            else:
                self.reminders.cancel(task.id)
        await self._announce_tasks()

    async def _announce_tasks(self) -> None:
        """Send the open tasks, so the panel never has to ask (F14 §5)."""
        if self.tasks is None:
            return
        rows = await self.tasks.listed()
        await self._send(
            TasksListed(
                payload=TasksListedPayload(
                    tasks=[
                        TaskRow(
                            task_id=UUID(row.id),
                            title=row.title,
                            remind_at=None if row.remind_at is None else row.remind_at.isoformat(),
                            status=row.status,
                        )
                        for row in rows
                    ]
                )
            )
        )

    async def _ask_about(self, row: PluginState) -> None:
        """Ask the user to approve one plugin's permissions (F10 §4.3)."""
        if self.plugins is None:
            return
        request_id = uuid4()
        self._asked[request_id] = row.id
        await self._send(
            PluginPermissionRequested(
                payload=PluginPermissionRequestedPayload(
                    request_id=request_id,
                    plugin_id=row.id,
                    name=row.name,
                    version=row.version,
                    source=row.source,
                    permissions=row.permissions,
                    permission_words=row.words,
                    tools=_plugin_tools(row),
                )
            )
        )

    async def _answer_permissions(
        self, request_id: UUID, *, granted: bool, scopes: list[str]
    ) -> None:
        """The user's answer to one approval screen."""
        plugin_id = self._asked.pop(request_id, None)
        if plugin_id is None or self.plugins is None:
            log.warning("plugins.answer_unknown")
            return
        if not granted:
            log.info("plugins.declined", plugin=plugin_id)
            await self._send_plugins(self.plugins.listed)
            return
        try:
            self.plugins.approve(plugin_id, scopes)
        except ValueError as error:
            # The manifest changed between the screen and the click, so the
            # user would be approving something they never read (F10 §4.3).
            log.warning("plugins.approval_mismatch", plugin=plugin_id, problem=error)
        await self._send_plugins(self.plugins.listed)

    async def _set_plugin_enabled(self, plugin_id: str, *, enabled: bool) -> None:
        if self.plugins is None:
            return
        state = self.plugins.set_enabled(plugin_id, enabled=enabled)
        await self._send(
            PluginStateChanged(
                payload=PluginStateChangedPayload(
                    plugin_id=plugin_id,
                    enabled=enabled and state is not None and state.state == "loaded",
                    reason="user" if state is not None else "load_failed",
                )
            )
        )
        await self._send_plugins(self.plugins.listed)

    async def _remove_plugin(self, plugin_id: str) -> None:
        if self.plugins is None:
            return
        self.plugins.remove(plugin_id)
        await self._send_plugins(self.plugins.listed)

    def _rules_changed(self) -> None:
        """Rebuild the rule router after the loaded set changed (T2.6).

        A plugin the user just approved whose phrases never reach the router is
        a plugin that looks broken; one they just turned off whose phrases
        still match is worse.
        """
        if self.pipeline is None or self.modes is None:
            return
        self.pipeline.rules_changed(RuleRouter([*self.pipeline.host.rules, *self.modes.rules()]))

    def _step_tools(self) -> dict[str, ToolDeclaration]:
        """Every loaded tool, by `plugin.tool`."""
        if self.pipeline is None:
            return {}
        return {
            f"{plugin.id}.{tool.name}": tool
            for plugin in self.pipeline.host.plugins.values()
            for tool in plugin.manifest.tools
        }

    async def _announce_modes(self) -> None:
        """The modes and what a step may do, for the editor (F11 section 5)."""
        if self.modes is None:
            return
        tools = [
            m.ModeTool(
                plugin=plugin,
                tool=tool.name,
                description=tool.description,
                params=tool.params,
            )
            for name, tool in sorted(self._step_tools().items())
            if tool.tier <= MAX_TIER and (plugin := name.split(".")[0]) != OWN
        ]
        modes = [
            m.ModeDetail(
                id=mode.id,
                name=mode.name,
                phrases=mode.trigger_phrases_json,
                steps=mode.steps_json,
                allow_only=mode.allowed_tools_json is not None,
            )
            for mode in self.modes.modes()
        ]
        await self._send(m.ModesListed(payload=m.ModesListedPayload(modes=modes, tools=tools)))

    async def _mode_frame(self, frame: Frame) -> bool:
        """What the mode editor sends. True if this frame was one of those."""
        if isinstance(frame, m.ModesSaved):
            await self._save_mode(frame)
        elif isinstance(frame, m.ModesDeleted):
            await self._delete_mode(frame.payload.id)
        else:
            return False
        return True

    async def _save_mode(self, frame: m.ModesSaved) -> None:
        if self._connection is None:
            return
        payload = frame.payload
        try:
            save_mode(
                Store(self._connection),
                mode_id=payload.id,
                name=payload.name,
                phrases=payload.phrases,
                steps=payload.steps,
                allow_only=payload.allow_only,
                tools=self._step_tools(),
            )
        except ModeError as error:
            await self._send(
                m.Error(
                    corr_id=frame.id,
                    payload=m.ErrorPayload(
                        code="setting_refused",
                        message=str(error),
                        command_id=None,
                        retryable=False,
                    ),
                )
            )
            return
        self._rules_changed()
        await self._announce_modes()

    async def _delete_mode(self, mode_id: str) -> None:
        if self._connection is None or self.modes is None:
            return
        store = Store(self._connection)
        mode = store.modes.get(mode_id)
        if mode is None:
            return
        if self.modes.active == mode.name:
            # A ceiling nobody can name is one nobody can leave.
            await self.modes.stop()
        delete_mode(store, mode_id)
        self._rules_changed()
        await self._announce_modes()

    async def _update_task(self, payload: TasksUpdatedPayload) -> None:
        """The panel's Done and Cancel buttons.

        Through the pipeline, as a turn, like every other way a tool runs: the
        Guard decides, the active mode's list applies, the turn opens a
        `commands` row and the call is appended to the audit chain. It used to
        call the host directly, which went through the Guard but outside a
        turn -- so the click ran and nothing recorded that it had (T2.43).
        """
        if self.pipeline is None:
            return
        tool = "complete_task" if payload.status == "done" else "cancel_task"
        await self.pipeline.panel_action(
            "tasks",
            tool,
            {"task_id": str(payload.task_id)},
            said=f"panel: {tool}",
            risk_tier=1,
        )

    async def handle(self, frame: Frame) -> None:
        if await self._before_the_pipeline(frame):
            return

        if self.pipeline is None:
            log.warning("ipc.frame.early", type=getattr(frame, "type", "?"))
            return

        if isinstance(frame, CaptureStart):
            self._dictation = frame.payload.dictation
            self._start(self._listen(self.pipeline, dictation=self._dictation))
        elif isinstance(frame, CaptureStop):
            self.pipeline.stop_capture()
        elif isinstance(frame, CommandSubmit):
            self._start(self.pipeline.typed(frame.payload.text, frame.payload.session_id))
        elif isinstance(frame, ConfirmationAnswered):
            self.pipeline.answer_confirmation(frame.payload)
        elif isinstance(frame, Cancel):
            self.pipeline.cancel(CancelledBy.SHELL)
        elif isinstance(frame, ModeActivate):
            self._start(self.pipeline.activate_mode(frame.payload.mode))
        elif await self._panel_frame(frame):
            pass
        elif isinstance(frame, MicMute):
            await self._mute(self.pipeline, frame.payload.muted)
        else:
            log.info("ipc.frame.ignored", type=getattr(frame, "type", "?"))

    async def _before_the_pipeline(self, frame: Frame) -> bool:
        """The frames answered without the pipeline. True if this was one.

        None of them is a request. A ping is liveness, `hello` is the shell
        connecting, and `briefing.dismissed` is the user cutting Scout off --
        and all three are answered on a start where the provider is missing or
        the speech model is absent, which is exactly when the shell most needs
        an answer.
        """
        if self.erased:
            # The core is on its way out, and a turn now would write a row into
            # what was just emptied.
            return True
        if isinstance(frame, Ping) and self.server is not None:
            await self.server.send(Pong(corr_id=frame.id))
            return True
        if isinstance(frame, Hello):
            # The briefing happens on a connection rather than on a request,
            # and only on the first of a run: a shell restart must not repeat
            # it (F16 AC3).
            self._start(self._brief())
            # Unlike the briefing, this is sent on every connection: the shell
            # cannot know what setup still needs until the core says, and a
            # shell that restarted mid-wizard has to pick the step back up.
            self._start(self._send_setup_status())
            self._start(self._send_state())
            return True
        if await self._setup_frame(frame):
            return True
        if isinstance(frame, BriefingDismissed):
            # AC5: a key, a click or a command stops the speech at once.
            if self.speaker is not None:
                self.speaker.interrupt()
            log.info("briefing.dismissed")
            return True
        return await self._data_frame(frame)

    async def _data_frame(self, frame: Frame) -> bool:
        """Reading the log, taking the data out, and taking it away.

        True if this was one. Only a frame from the shell gets here: there is
        no tool for any of them, so nothing the model or a page says can reach
        them. The word the user typed was checked where the frame was parsed.
        """
        if self._connection is None:
            return False
        if isinstance(frame, m.DataExport):
            await self._export(self._connection)
        elif isinstance(frame, m.DataErase):
            await self._erase(self._connection, frame.payload)
        elif isinstance(frame, m.Query) and frame.payload.resource == "actions":
            await self._read_log(self._connection, frame)
        elif isinstance(frame, m.Query) and frame.payload.resource == "metrics":
            await self._read_usage(self._connection, frame)
        elif isinstance(frame, m.ActionsVerify):
            await self._check_log(self._connection, frame)
        else:
            return False
        return True

    async def _read_log(self, connection: Connection, frame: m.Query) -> None:
        """One page of the action log (F17 §4.1)."""
        asked = frame.payload
        zone = (self._settings or Settings()).timezone
        try:
            page = read_page(
                connection,
                LogFilter.model_validate(asked.filter),
                zone=zone,
                limit=asked.limit,
                cursor=asked.cursor,
            )
        except (ValidationError, LogQueryError):
            # What was asked for is not repeated: it came over the socket.
            log.warning("actions.bad_query")
            await self._refuse(frame, "bad_query", "The action log cannot be filtered like that.")
            return
        await self._send(
            m.QueryResult(
                corr_id=frame.id,
                payload=m.QueryResultPayload(
                    resource="actions",
                    rows=[row.model_dump(mode="json") for row in page.rows],
                    next_cursor=page.next_cursor,
                ),
            )
        )

    async def _read_usage(self, connection: Connection, frame: m.Query) -> None:
        """The dashboard's numbers (F23 §4.5)."""
        settings = self._settings or Settings()
        try:
            wanted = UsageFilter.model_validate(frame.payload.filter)
        except ValidationError:
            await self._refuse(frame, "bad_query", "The usage cannot be asked for like that.")
            return
        rows = read_usage(
            connection,
            wanted,
            today=today_in(settings.timezone),
            zone=settings.timezone,
            budget=budget_in_force(connection, settings),
        )
        await self._send(
            m.QueryResult(
                corr_id=frame.id,
                payload=m.QueryResultPayload(resource="metrics", rows=rows, next_cursor=None),
            )
        )

    def _started(self) -> None:
        """The user did something else, so an offer that was waiting is over (F21 §4.6)."""
        if self.suggestions is not None:
            self.suggestions.drop()

    async def _finished(self, outcomes: Outcomes, decision: Decision) -> None:
        """What happens once a command is over. None of it is worth a command that worked."""
        if self.erased:
            return
        if outcomes.status == "ok" and not outcomes.spoken and decision.route != "panel":
            # A reply that was read aloud has already said that it is done, and a
            # click in a panel shows it.
            self._start(self.chimes.play(DONE))
        await self._count(outcomes)
        if self.suggestions is not None:
            try:
                await self.suggestions.after(outcomes, decision)
            except DatabaseError as error:
                log.warning("suggestion.not_offered", problem=error)
        await self._notice(outcomes)

    async def _notice(self, outcomes: Outcomes) -> None:
        """Offer to remember something the user said in passing (F15 §4.8).

        Only after the brain's own turns, which are where people explain themselves,
        and which never end with a suggestion as well. Only what the user said is
        looked at, whatever the turn went on to read.
        """
        if (
            self.memory is None
            or self._settings is None
            or not self._settings.suggestions
            or outcomes.route != "llm"
            or outcomes.status != "ok"
            or outcomes.offered_memory
            or self._forbidden(REMEMBER)
        ):
            return
        line = self._noticer.notice(outcomes.transcript)
        if line is None:
            return
        started = self.memory.now() - timedelta(milliseconds=outcomes.total_ms)
        try:
            if self.memory.saved_since(started) or self.memory.knows(line.content):
                return
            if await self.propose_memory(line.content, kind=line.kind) is not None:
                self._noticer.offered(line)
        except DatabaseError as error:
            log.warning("memory.not_offered", problem=error)

    def _forbidden(self, tool: str) -> bool:
        """Whether the mode that is on leaves this tool out."""
        allowed = None if self._guard is None else self._guard.allowed_tools
        return allowed is not None and tool not in allowed

    async def _count(self, outcomes: Outcomes) -> None:
        """Count a command, and say so to an open dashboard (F23 §4.1)."""
        if self._connection is None or self._settings is None:
            return
        try:
            day = count_command(self._connection, str(outcomes.command_id), self._settings.timezone)
        except DatabaseError as error:
            log.warning("usage.not_counted", problem=error)
            return
        if day is not None:
            await self._send(
                m.MetricsUpdated(
                    payload=m.MetricsUpdatedPayload(
                        day=day.day,
                        commands=day.commands,
                        ok=day.ok,
                        avg_total_ms=day.avg_total_ms,
                        tokens=day.tokens or 0,
                    )
                )
            )

    async def _check_log(self, connection: Connection, frame: m.ActionsVerify) -> None:
        """Whether the audit chain adds up, because the user asked (F17 §4.9)."""
        check = check_log(connection)
        await self._send(
            m.ActionsVerified(
                corr_id=frame.id,
                payload=m.ActionsVerifiedPayload(
                    checked=check.checked,
                    ok=check.ok,
                    problems=tuple(
                        m.LogProblem(action_id=each.action_id, problem=each.problem)
                        for each in check.problems
                    ),
                ),
            )
        )

    async def _export(self, connection: Connection) -> None:
        """Write the zip on this thread, which is the one the store belongs to."""
        try:
            export = export_all(connection, _exports_dir())
        except OSError as error:
            log.warning("store.export_failed", problem=error)
            why = error.strerror or "no reason given"
            await self._say_failed(f"The export could not be written: {why}")
            return
        await self._send(
            m.DataExportReady(
                payload=m.DataExportReadyPayload(path=str(export.path), bytes=export.bytes)
            )
        )

    async def _erase(self, connection: Connection, payload: m.DataErasePayload) -> None:
        left: list[str] = []
        try:
            if payload.scope == "all":
                left = await self._erase_all(connection, keys=payload.keys)
            elif self.memory is not None:
                if payload.scope == "last_hour":
                    erase_talk_since(connection, datetime.now(UTC) - AN_HOUR)
                    await self.memory.forget_recent(AN_HOUR)
                else:
                    await self.memory.forget_all()
        except (DatabaseError, SecretStoreError) as error:
            # Said, because the one thing worse than data that will not go is a
            # user who believes that it went.
            log.exception("store.erase_failed", problem=error)
            await self._say_failed("Not everything could be deleted. Try again.")
            return
        await self._send(m.DataErased(payload=m.DataErasedPayload(scope=payload.scope, left=left)))
        if self.erased:
            await self._send(m.Shutdown(payload=m.ShutdownPayload(reason="user")))
            self.stopped.set()

    async def _say_failed(self, message: str) -> None:
        await self._send(
            m.Error(
                payload=m.ErrorPayload(
                    code="internal", message=message, command_id=None, retryable=True
                )
            )
        )

    async def _erase_all(self, connection: Connection, *, keys: bool) -> list[str]:
        """Empty the store now, and leave the open files for when it is closed."""
        await self.wake.close()
        await self._stop_turns()
        refs = [secret_ref_for("provider", kind) for kind in KINDS]
        refs += [row.secret_ref for row in Store(connection).providers.all() if row.secret_ref]
        delete_all(connection, confirmation=ERASE_CONFIRMATION)
        self.erased = True
        left = await asyncio.to_thread(erase_files, app_paths(), database_closed=False)
        return left + (erase_keys(refs) if keys else [])

    async def _brief(self) -> None:
        """Say what is waiting, once, when the shell first connects (F16).

        Failures are logged and dropped: a briefing is a courtesy, and a core
        that fails to start because it could not greet the user is worse than a
        quiet start.
        """
        if self._briefed or self.briefing is None:
            return
        self._briefed = True
        try:
            lines = await self.briefing.compose()
        except (OSError, StoreError) as error:
            log.warning("briefing.failed", problem=error)
            return
        if not lines:
            return

        await self._send(
            m.BriefingReady(
                payload=m.BriefingReadyPayload(
                    lines=tuple(m.BriefingLine(kind=line.kind, text=line.text) for line in lines),
                    spoken=self.briefing.spoken,
                )
            )
        )
        if self.briefing.spoken and self.speaker is not None:
            # §4.4: speech obeys the F4 mute, which the speaker already knows
            # about -- a muted Scout shows the briefing and stays quiet.
            await self.speaker.say(" ".join(line.text for line in lines))

    async def _mute(self, pipeline: Pipeline, muted: bool) -> None:
        self._muted = muted
        self.wake.set_muted(muted)
        if muted:
            # The device is released, and not only ignored (F1 §4.6).
            pipeline.drop_capture()
        if self.speaker is not None:
            self.speaker.set_muted(muted)
        await self._say_setting("mic.muted", muted)

    async def _woken(self) -> None:
        """The wake word was heard: the same capture the hotkey opens (F1 §4.4)."""
        if self.pipeline is None or self.erased:
            self.wake.set_busy(False)
            return
        # Beside the recording, which must not wait for a sound to finish.
        self._start(self.chimes.play(WAKE))
        self._start(self._listen(self.pipeline, dictation=False))

    def _chime_wanted(self, name: str) -> bool:
        settings = self._settings
        if settings is None or self._muted:
            return False
        return settings.chime_on_wake if name == WAKE else settings.chime_on_done

    async def _listen(self, pipeline: Pipeline, *, dictation: bool) -> None:
        try:
            capture = self._capture()
        except VadError as problem:
            # Without the model that hears silence a recording would not end.
            log.warning("capture.unavailable", problem=problem)
            self.wake.set_busy(False)
            await self._say_failed("Scout cannot listen yet: a speech model is missing.")
            return
        await pipeline.spoken(capture, dictation=dictation)

    def _wake_changed(self, state: str) -> None:
        self._start(self._say_setting("wake_word.state", state))

    async def _announce_microphone(self) -> None:
        """What the switches for listening have to show (F1 §4.4, §4.6)."""
        if self._settings is None:
            return
        await self._say_setting("wake_word", self._settings.wake_word)
        await self._say_setting("mic.muted", self._muted)
        await self._say_setting("wake_word.state", self.wake.state)

    async def _say_setting(self, key: str, value: str | bool) -> None:
        await self._send(m.SettingsChanged(payload=m.SettingsChangedPayload(key=key, value=value)))

    def _capture(self) -> Capture:
        """A fresh capture. One per turn: a capture is used once."""
        # A fresh detector too: it carries state between frames, so a reused
        # one would start the next capture in the middle of the last utterance.
        return Capture(MicrophoneSource(), SileroVad(), limits=CaptureLimits(), muted=self._muted)

    def _start(self, work: Coroutine[object, object, object]) -> None:
        """Run a turn without blocking the frame reader.

        A turn that awaited here would stop the core reading frames, which
        means a cancel or a confirmation could never arrive -- the two things a
        running turn is most likely to need.
        """
        task = asyncio.ensure_future(work)
        self._turns.add(task)
        task.add_done_callback(self._turns.discard)

    def _mic_test(self, on: bool) -> None:
        """One test at a time: a second start replaces the first."""
        if self._metering is not None:
            self._metering.cancel()
            self._metering = None
        if on:
            self._metering = asyncio.create_task(
                measure(MicrophoneSource, self._say_level, muted=lambda: self._muted)
            )

    async def _say_level(self, level: float, running: bool, problem: str | None) -> None:
        await self._send(
            m.MicLevel(payload=m.MicLevelPayload(level=level, running=running, problem=problem))
        )

    async def close(self) -> None:
        """Stop anything still running, so shutdown does not leave a turn."""
        self._mic_test(False)
        await self.wake.close()
        if self.reminders is not None:
            await self.reminders.stop()
        await self._stop_turns()
        if self.modes is not None:
            await self.modes.close()

    async def _stop_turns(self) -> None:
        if self.pipeline is not None:
            self.pipeline.cancel(CancelledBy.SHELL)
        for task in list(self._turns):
            task.cancel()
        if self._turns:
            await asyncio.gather(*self._turns, return_exceptions=True)

    async def _setup_frame(self, frame: Frame) -> bool:
        """First-run setup and the model download (T2.41). True if this was one.

        Answered before the pipeline, like the briefing, and for the same
        reason turned around: these are exactly the frames a core with no
        provider, no name and no speech model has to be able to answer. A
        wizard that needed a working Scout to set Scout up would never finish.
        """
        if isinstance(frame, m.SetupRefresh):
            # A key was stored or removed, which the core cannot see happen.
            await self._use_models()
            await self._announce_settings()
            await self._send_setup_status()
        elif isinstance(frame, m.SetupCompleted):
            if self._connection is not None:
                setup.complete(self._connection)
            await self._send_setup_status()
        elif isinstance(frame, m.SettingsSet) and (
            frame.payload.key == "offline" and frame.payload.value is True
        ):
            self._start(self._go_offline())
        elif isinstance(frame, m.SettingsSet):
            await self._apply_setting(frame.payload.key, frame.payload.value, asked=frame.id)
        elif isinstance(frame, m.RemoteConfigChanged):
            await self._use_remote(frame.payload.config)
        elif isinstance(frame, m.ModelsEnsure):
            self._start(self._download_models())
        elif isinstance(frame, m.MicTest):
            self._mic_test(frame.payload.on)
            if not frame.payload.on:
                await self._say_level(0.0, False, None)
        else:
            return False
        return True

    async def _go_offline(self) -> None:
        """Turn the switch on, once it is certain that there is a model (F22 §4.5)."""
        if self._connection is None:
            return
        try:
            note = await offline.prepare(self._connection)
        except ProviderError as problem:
            log.info("offline.not_ready")
            await self._send(
                m.Error(
                    payload=m.ErrorPayload(
                        code="provider_unavailable",
                        message=str(problem),
                        command_id=None,
                        retryable=True,
                    )
                )
            )
            return
        await self._apply_setting("offline", True, note=note)

    async def _use_models(self, *, was: Settings | None = None, note: str | None = None) -> None:
        """Think and transcribe with what the settings name now, and say what it is."""
        if self._connection is None or self._settings is None or self.pipeline is None:
            return
        self._provider = _provider(self._settings, self._connection)
        if was is not None and was.speech_stays_here != self._settings.speech_stays_here:
            # Only then: a model that is loaded takes seconds to load again.
            self._transcriber = _transcriber(self._settings)
        self.pipeline.models_changed(self._provider, self._transcriber)
        await self._announce_provider(note)

    def _offers_wanted(self) -> bool:
        return (
            self._settings is not None
            and self._settings.suggestions
            and self._remote.allows("suggestions")
        )

    async def _use_remote(self, text: str) -> None:
        """The signed file changed while Scout was running (T3.19)."""
        self._remote = remote.read(text)
        log.info(
            "remote.changed", serial=self._remote.serial, plugins_blocked=len(self._remote.blocked)
        )
        if not self._offers_wanted() and self.suggestions is not None:
            self.suggestions.drop()
        if self.plugins is not None and self.plugins.block(self._remote.blocked):
            await self._announce_plugins()

    async def _announce_settings(self) -> None:
        """Every setting as it is, so that a screen never shows a blank or a guess."""
        if self._connection is None or self._settings is None:
            return
        await self._send(
            m.SettingsListed(
                payload=m.SettingsListedPayload(
                    settings=preferences.listed(self._connection, self._settings),
                    providers=preferences.providers(self._connection),
                )
            )
        )

    async def _announce_suggestions(self) -> None:
        """Whether offers are on, which the switch in the panel has to show."""
        if self._settings is not None:
            await self._send(
                m.SettingsChanged(
                    payload=m.SettingsChangedPayload(
                        key="suggestions", value=self._settings.suggestions
                    )
                )
            )

    async def _announce_provider(self, note: str | None = None) -> None:
        if self._settings is None:
            return
        await self._send(
            m.ProviderChanged(
                payload=m.ProviderChangedPayload(
                    name=None if self._provider is None else self._provider.name,
                    local=is_local(self._provider),
                    speech_local=self._settings.speech_stays_here,
                    offline=self.offline,
                    note=note,
                )
            )
        )

    async def _apply_setting(
        self, key: str, value: object, *, note: str | None = None, asked: UUID | None = None
    ) -> None:
        """Write one setting and say what was written, or why it was not."""
        if self._connection is None or self._settings is None:
            return
        try:
            # On this thread, not in `to_thread`: the store connection belongs
            # to the thread that opened it, and writing a small TOML file is
            # not worth a thread anyway.
            updated, stored = setup.apply_setting(
                self._connection,
                self._settings,
                key,
                value,
                config_file=self._config_file,
            )
        except ConfigError as problem:
            # Said as an error rather than silently dropped: a settings screen
            # whose save failed quietly is the worst kind.
            log.warning("setup.setting_refused", key=key, problem=problem)
            await self._send(
                m.Error(
                    # Which change it answers, so that the right control goes back.
                    corr_id=asked,
                    payload=m.ErrorPayload(
                        code="setting_refused",
                        message=str(problem),
                        command_id=None,
                        retryable=False,
                    ),
                )
            )
            return

        was, self._settings = self._settings, updated
        if self._folders is not None:
            self._folders.choose(updated.file_folders)
        await self._send(m.SettingsChanged(payload=m.SettingsChangedPayload(key=key, value=stored)))
        if key == "suggestions" and not updated.suggestions and self.suggestions is not None:
            self.suggestions.drop()
        if key in {"offline", "provider", "stt_engine", "daily_token_budget"} or key.startswith(
            preferences.PROVIDER_PREFIX
        ):
            await self._use_models(was=was, note=note)
        if key in {"spoken_replies", "reply_length"}:
            self._use_voice()
        if key == "start_at_login":
            self._start(_reconcile_autostart(updated))
        if key in {"wake_word", "wake_word_on_battery"}:
            self._start(self.wake.apply(updated))
        await self._announce_settings()
        await self._send_setup_status()

    async def _send_setup_status(self) -> None:
        """Say what first-run setup still needs (`07-quality.md` §12)."""
        if self._connection is None or self._settings is None:
            return
        try:
            # Two halves, deliberately: the digests of 215 MB of models are
            # checked in a worker thread, and the store is read here, because a
            # SQLite connection cannot be used from another thread.
            absent = [model.name for model in await asyncio.to_thread(models.missing)]
            state = setup.status(self._connection, self._settings, models_missing=absent)
        except (OSError, StoreError) as problem:
            log.warning("setup.status_failed", problem=problem)
            return
        await self._send(
            m.SetupStatus(
                payload=m.SetupStatusPayload(
                    remaining=state.remaining,
                    display_name=state.display_name,
                    provider=state.provider,
                    has_key=state.has_key,
                    offline=state.offline,
                    models_missing=state.models_missing,
                    models_total=state.models_total,
                    completed_version=state.completed_version,
                )
            )
        )

    async def _download_models(self) -> None:
        """Fetch what `models.toml` pins and this machine does not have.

        One run at a time: `models.ensure` arriving twice -- a double click, or
        a shell that reconnected -- must not have two threads writing the same
        `.part` file.
        """
        if self._downloading:
            log.info("models.already_running")
            return
        self._downloading = True
        try:
            await self._fetch_missing()
        finally:
            self._downloading = False
        await self._send_setup_status()

    async def _fetch_missing(self) -> None:
        wanted = await asyncio.to_thread(models.missing)
        installed: list[str] = []
        problem: str | None = None

        for index, model in enumerate(wanted, start=1):
            report = _Throttle(self._send, loop=asyncio.get_running_loop())
            try:
                await asyncio.to_thread(
                    models.fetch,
                    model,
                    on_progress=report,
                    index=index,
                    of=len(wanted),
                )
            except models.DownloadError as error:
                # Stop at the first failure rather than trying the rest: they
                # share one cause more often than not (no network, a proxy),
                # and a wizard reporting nine failures helps nobody.
                problem = str(error)
                log.warning("models.failed", model=model.name, problem=error)
                break
            installed.append(model.name)

        still = [model.name for model in await asyncio.to_thread(models.missing)]
        if installed and self._settings is not None:
            await self.wake.apply(self._settings, again=True)
        await self._send(
            m.ModelsReady(
                payload=m.ModelsReadyPayload(
                    installed=tuple(installed),
                    still_missing=tuple(still),
                    error=problem,
                )
            )
        )

    async def _send(self, frame: Frame) -> None:
        await self._deliver(frame)

    async def _deliver(self, frame: Frame) -> bool:
        """`_send`, for the one sender that has to know whether it arrived."""
        return self.server is not None and await self.server.send(frame)


def _plugin_tools(row: PluginState) -> list[PluginTool]:
    """A plugin's tools as the approval screen lists them."""
    return [
        PluginTool(name=tool.name, description=tool.description, risk_tier=int(tool.tier))
        for tool in row.declared
    ]


class _Throttle:
    """Turns a download's byte-by-byte progress into frames worth sending.

    `models.fetch` reports every 64 KiB, which for the 145 MB speech model is
    about 2,300 callbacks -- and it reports them from a worker thread, where
    nothing may touch the event loop. So this does two things: it drops
    anything that has not moved the bar by a percent or waited a quarter of a
    second, and it hands what survives to the loop rather than sending it here.

    The first and last report of each model always go through: a progress bar
    that starts at 7% or stops at 99% looks broken in the one place where the
    user is watching it.
    """

    #: A hundredth of the file, or a quarter of a second, whichever comes first.
    STEP = 0.01
    SECONDS = 0.25

    def __init__(
        self, send: Callable[[Frame], Coroutine[object, object, None]], *, loop: AbstractEventLoop
    ) -> None:
        self._send = send
        self._loop = loop
        self._at = -1.0
        self._when = 0.0

    def __call__(self, progress: models.Progress) -> None:
        now = time.monotonic()
        done = progress.done_bytes == progress.total_bytes
        first = self._at < 0
        moved = progress.fraction - self._at >= self.STEP
        waited = now - self._when >= self.SECONDS
        if not (first or done or (moved and waited)):
            return
        self._at = progress.fraction
        self._when = now
        frame = m.ModelsProgress(
            payload=m.ModelsProgressPayload(
                name=progress.name,
                done_bytes=progress.done_bytes,
                total_bytes=progress.total_bytes,
                index=progress.index,
                of=progress.of,
            )
        )
        # From the worker thread to the loop. `run_coroutine_threadsafe` rather
        # than `call_soon_threadsafe`: sending is a coroutine, and the future is
        # dropped on purpose -- a progress frame that could not be sent is not
        # worth stopping a download for.
        asyncio.run_coroutine_threadsafe(self._send(frame), self._loop)


def _shipped_plugins() -> Path:
    """Where the plugins Scout ships with live.

    Both roots are loaded, not one or the other. The first version stopped at
    the first folder that existed, and `paths.create()` makes the user's plugin
    folder on every start -- so on a real installation the shipped plugins were
    shadowed by an empty directory and the rule route had no rules at all. The
    only way to see that is to start the core and ask it what it loaded, which
    is why the smoke test that found it is worth more than the unit test that
    did not.

    Shipped first, so that `02-architecture.md`'s built-ins are in place before
    anything the user installed, and so that a user folder claiming a built-in's
    id is the one refused (F10 §12, answered in `plugins/registry.py`).

    A build carries them inside the bundle, so there the answer comes from the
    bundle and never from counting folders up from this file: how many there are
    depends on where the installer put things, and everything found here is
    approved without asking.
    """
    bundled = getattr(sys, "_MEIPASS", "")
    if bundled:
        return Path(str(bundled)) / "plugins"
    return Path(__file__).resolve().parents[3] / "plugins"


def _built_with() -> dict[str, str]:
    """The digest of each plugin this build was made with (T2.57).

    In a module that `scout-core.spec` writes into the executable, and not in a
    file beside the plugins, where whatever changed them could change it too. A
    checkout has no such module: there the plugins change because somebody edits
    them.
    """
    try:
        shipped = importlib.import_module("scout_shipped")
    except ModuleNotFoundError:
        return {}
    return dict(shipped.DIGESTS)


def _capabilities(cache_dir: Path, folders: GrantedFolders) -> Capabilities:
    """What this machine can do. Windows only, which is all v0.1 ships.

    `cache_dir` is where a screenshot is written: `06-data-model.md` §1 says
    the cache holds "screenshots awaiting a request" and is emptied on start,
    so the capability is told the folder rather than choosing one. `folders` is
    where the user's files may be reached; the session keeps it, to change it when
    the setting does.
    """
    return Capabilities(
        apps=WindowsApps(),
        browser=WindowsBrowser(),
        audio=WindowsAudio(),
        media=WindowsMedia(),
        display=WindowsDisplay(),
        power=WindowsPower(),
        keyboard=WindowsKeyboard(),
        clipboard=WindowsClipboard(),
        screen=WindowsScreen(cache_dir),
        files=WindowsFiles(folders),
        file_changes=WindowsFileChanges(folders),
    )


def _provider(settings: Settings, connection: Connection) -> Provider | None:
    """The model the settings and the `providers` table name, or None (T2.30).

    None is not a failure: the pipeline answers "No model is configured" and the
    rule router keeps working, which is what a first run looks like before
    anyone has pasted a key.
    """
    try:
        return provider_for(connection, settings)
    except SecretStoreError as error:
        # Credential Manager itself is unreachable. The core still starts; the
        # brain route says the model is unavailable until it is fixed.
        log.warning("brain.unavailable", problem=error)
        return None


def _exports_dir() -> Path:
    """Where an export goes: Downloads, where a user looks for a file."""
    downloads = Path.home() / "Downloads"
    return downloads if downloads.is_dir() else Path.home()


def _keys_status() -> int:
    """Say which providers have a key stored, and never what any of them is.

    The question "is there a key?" is answerable without the value: `secret_exists`
    reads the entry and returns a boolean, so nothing but the words "stored" and
    "missing" can reach the terminal. That is the whole command -- a status that
    showed a prefix, a length or a fingerprint would be a status that leaks a
    little, and there is no version of a little that is safe to put in a
    terminal, a screenshot or a support thread.
    """
    try:
        stored = {kind: secret_exists(secret_ref_for("provider", kind)) for kind in KINDS}
    except SecretStoreError as error:
        sys.stdout.write(f"{error}\n")
        return 1

    width = max(len(kind) for kind in KINDS)
    for kind, present in stored.items():
        sys.stdout.write(f"{kind:<{width}}  {'stored' if present else 'missing'}\n")
    return 0


def _read_key(kind: str, *, from_stdin: bool) -> str | None:
    """The key itself, read without echoing it or logging it.

    None means there was nothing to read: an empty pipe, or a windowed build
    (T2.24) started with no standard input at all.
    """
    if not from_stdin:
        return getpass.getpass(f"Paste the {kind} key (nothing is shown as you type): ").strip()
    if sys.stdin is None:
        sys.stdout.write("nothing was piped in: there is no standard input\n")
        return None
    # One line, and only the first: a key is one line, and reading the rest
    # would turn a stray newline into part of the secret.
    return sys.stdin.readline().strip()


def _keys(action: str, provider: str, *, from_stdin: bool = False) -> int:
    """Store or remove a provider key, in Credential Manager and nowhere else.

    The value is read with `getpass`, so it is never echoed to the terminal,
    never written to the settings file or the database, and never logged: the
    only things recorded are the reference and its length
    (`04-security-privacy.md` §2). Printed rather than logged, because somebody
    is watching the terminal for the answer.

    `--stdin` is how onboarding stores a key (T2.41). The shell runs this as a
    child process and writes the key to its standard input, because the two
    other routes are both wrong: `05-ipc-protocol.md` §8 says a secret is never
    sent over IPC, and a key passed as a command-line argument is readable by
    every other process on the machine. Standard input is neither, and it means
    the wizard stores a key through exactly the path `scout keys set` already
    uses rather than through a second implementation in the shell.
    """
    kind = provider.strip().lower()
    if kind not in KINDS:
        sys.stdout.write(f"{provider!r} is not a provider. Choose one of: {', '.join(KINDS)}.\n")
        return 2

    ref = secret_ref_for("provider", kind)
    try:
        if action == "remove":
            delete_secret(ref)
            sys.stdout.write(
                f"Removed the key for {kind} (Scout / {ref}). "
                "Scout will report the model as unavailable until a key is stored again.\n"
            )
            return 0

        key = _read_key(kind, from_stdin=from_stdin)
        if not key:
            sys.stdout.write("Nothing was entered, so nothing was stored.\n")
            return 1
        write_secret(ref, key)
        del key  # The value has been handed over; nothing here keeps it.
    except SecretStoreError as error:
        sys.stdout.write(f"{error}\n")
        return 1

    with open_store() as connection:
        row = ensure_provider(connection, kind)

    if row is None:
        sys.stdout.write(
            f"Stored the key for {kind} under Scout / {ref}. "
            f"{kind} still needs a provider row naming its model and base URL.\n"
        )
        return 0

    default = " It is the default provider." if row.is_default else ""
    sys.stdout.write(
        f"Stored the key for {kind} under Scout / {ref}, model {row.model}.{default}\n"
    )
    return 0


def _transcriber(settings: Settings) -> Transcriber | None:
    """The engine the settings name, or None when its model is missing."""
    try:
        return transcriber_for(settings)
    except TranscriptionError as error:
        log.warning("stt.unavailable", problem=error)
        return None


def _speaker(settings: Callable[[], Settings]) -> Speaker | None:
    """The voice, or None when it is not installed."""
    try:
        return Speaker(PiperTts(rate=lambda: settings().speech_rate))
    except SpeechError as error:
        log.warning("tts.unavailable", problem=error)
        return None


async def _until_stopped(stop: asyncio.Event) -> None:
    """Wait for Ctrl+C, for the shell to close the process, or for `stop`."""
    loop = asyncio.get_running_loop()
    for name in ("SIGINT", "SIGTERM"):
        if (received := getattr(signal, name, None)) is not None:
            with contextlib.suppress(NotImplementedError, ValueError):
                # Windows has no add_signal_handler for every signal; the
                # KeyboardInterrupt path below covers it.
                loop.add_signal_handler(received, stop.set)
    with contextlib.suppress(KeyboardInterrupt):
        await stop.wait()


def _parse(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="scout", description="Scout's core service")
    parser.add_argument(
        "--health",
        action="store_true",
        help="report one health line and exit, without listening",
    )
    parser.add_argument(
        "--verify-audit",
        action="store_true",
        help="check the audit log's hash chain and exit; 1 means it was altered",
    )

    commands = parser.add_subparsers(dest="command")
    autostart = commands.add_parser("autostart", help="start Scout when you sign in")
    autostart.add_argument(
        "action",
        choices=("on", "off", "status"),
        help="register the logon entry, remove it, or say what Windows has",
    )
    keys = commands.add_parser("keys", help="store or remove a provider key")
    actions = keys.add_subparsers(dest="action", required=True)
    actions.add_parser("status", help="say which providers have a key stored")
    for action, what in (
        ("set", "ask for a key and store it in Credential Manager"),
        ("remove", "delete a stored key"),
    ):
        one = actions.add_parser(action, help=what)
        one.add_argument("provider", help=f"which provider: {', '.join(KINDS)}")
        if action == "set":
            one.add_argument(
                "--stdin",
                action="store_true",
                help="read the key from standard input instead of asking for it",
            )

    return parser.parse_args(argv)


def run(argv: Sequence[str] | None = None) -> int:
    """Run :func:`main` on a fresh event loop.

    Returns:
        The exit code to hand to the operating system.
    """
    return asyncio.run(main(argv))
