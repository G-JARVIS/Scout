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
import platform
import signal
import sys
from collections.abc import Coroutine, Sequence
from dataclasses import replace
from pathlib import Path

from scout import __version__
from scout.audio import Capture, CaptureLimits, MicrophoneSource, SileroVad
from scout.autostart import TASK_NAME, Autostart, AutostartError, State
from scout.brain import KINDS, Provider, ensure_provider, provider_for
from scout.briefing import Briefing
from scout.bus import EventBus
from scout.cancel import CancelledBy
from scout.capabilities.apps import WindowsApps
from scout.capabilities.clipboard import WindowsClipboard
from scout.capabilities.keyboard import WindowsKeyboard
from scout.capabilities.screen import WindowsScreen
from scout.capabilities.system import WindowsAudio, WindowsDisplay, WindowsMedia, WindowsPower
from scout.capabilities.tasks import StoredTasks
from scout.capabilities.web import WindowsBrowser
from scout.config import (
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
    BriefingDismissed,
    Cancel,
    CaptureStart,
    CaptureStop,
    CommandSubmit,
    ConfirmationAnswered,
    Hello,
    MicMute,
    ModeActivate,
    Ping,
    Pong,
)
from scout.log import configure_logging, get_logger
from scout.modes import ModeRunner
from scout.pipeline import Pipeline
from scout.plugins import PluginHost
from scout.router import RuleRouter
from scout.sdk import Capabilities
from scout.store import Connection, RetentionJob, empty_cache, open_store
from scout.store.connection import StoreError
from scout.store.records import start_session, verify_chain
from scout.stt import Transcriber, TranscriptionError, transcriber_for
from scout.tts import PiperTts, Speaker, SpeechError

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
            session.server = IpcServer(session.handle)
        except TokenMissingError as error:
            # Checked before the database is opened, because a core nobody can
            # talk to should not be unlocking the user's data -- and because
            # the person running it by hand gets this answer either way. Not a
            # crash and not a silent fallback: the shell starts the core.
            log.warning("core.no_token", problem=str(error))
            return 2

        with open_store() as connection:
            session.build(settings, connection)
            retention = RetentionJob(connection, logs_dir=paths.logs_dir)
            await retention.start()
            await session.server.start()
            try:
                await _until_stopped()
            finally:
                await retention.stop()
                await session.close()
                await session.server.stop()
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
        return _keys(options.action, options.provider)
    return None


async def _autostart(action: str, settings: Settings, config_file: Path) -> int:
    """`scout autostart on|off|status`.

    The setting and the Task Scheduler entry are written together, because a
    user who turns this on in a terminal and finds it off in the settings
    screen has been lied to by one of them.
    """
    entry = Autostart(executable=_executable(), arguments=_start_arguments())
    if action == "status":
        state = await entry.state()
        sys.stdout.write(
            f"start at login: {state.value} (setting: "
            f"{'on' if settings.start_at_login else 'off'})\n"
            f"  runs: {entry.entry.runs}\n"
        )
        return 0 if state is not State.UNSUPPORTED else 1

    wanted = action == "on"
    try:
        state = await entry.apply(wanted=wanted)
    except AutostartError as error:
        sys.stdout.write(f"Windows refused: {error}\n")
        return 1

    if state is State.UNSUPPORTED:
        sys.stdout.write("Starting at login needs Windows' task scheduler.\n")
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
        state = await Autostart(executable=_executable(), arguments=_start_arguments()).apply(
            wanted=settings.start_at_login
        )
    except AutostartError as error:
        # Logged, not raised: Scout is already running, so the only thing lost
        # is the next start, and a core that refused to come up because of it
        # would lose this one too.
        log.warning("autostart.not_applied", problem=str(error))
        return
    log.info("autostart.checked", state=state.value, wanted=settings.start_at_login)


def _executable() -> Path:
    """What Windows should start: the packaged build, or this interpreter."""
    return Path(sys.executable)


def _start_arguments() -> str:
    """What to pass it. A checkout needs `-m scout`; a build needs nothing."""
    return "" if Path(sys.executable).stem.casefold() == "scout" else "-m scout"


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
        sys.stdout.write(f"  action {link.action_id} (seq {link.seq}): {link.problem}\n")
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
        self.speaker: Speaker | None = None
        self._muted = False
        self._dictation = False
        self._settings: Settings | None = None
        self._turns: set[asyncio.Task[object]] = set()
        self.briefing: Briefing | None = None
        self._briefed = False

    def build(self, settings: Settings, connection: Connection) -> None:
        """Assemble the pipeline from the settings. Called once, at start-up.

        Every piece is optional on purpose. A machine with no speech model, no
        voice or no provider key still runs: the pipeline says what it cannot
        do rather than failing to start, because a core that refuses to come up
        is a core the shell reports as crashed.
        """
        self._settings = settings
        paths = app_paths()

        guard = Guard()
        host = PluginHost(guard, _capabilities(paths.cache_dir))
        for folder in _plugin_folders(paths.plugins_dir):
            host.load_all(folder)

        # The one capability that needs the host: a mode runs other plugins'
        # tools, so it cannot be built before them (T2.3).
        self.modes = ModeRunner(host, guard, connection=connection, send=self._send)
        # The other one that needs the store: a task is a row, and a plugin
        # reaches it through the `tasks` scope rather than opening the database
        # (T2.15).
        self.tasks = StoredTasks(connection, zone=settings.timezone)
        # F16: it reads the same task store a plugin would, and nothing else.
        self.briefing = Briefing(self.tasks, mode=settings.briefing)
        host.capabilities = replace(host.capabilities, modes=self.modes, tasks=self.tasks)

        self.speaker = _speaker()
        provider = _provider(settings, connection)
        self.pipeline = Pipeline(
            send=self._send,
            host=host,
            # Two sources, composed here: the phrases the plugins declare, and
            # the trigger phrases the user wrote on their modes.
            router=RuleRouter([*host.rules, *self.modes.rules()]),
            guard=guard,
            connection=connection,
            transcriber=_transcriber(settings),
            speaker=self.speaker,
            provider=provider,
            session_id=start_session(connection, channel="voice"),
            mask_sensitive=settings.mask_sensitive,
        )
        log.info(
            "core.built",
            plugins=len(host.plugins),
            tools=len(host.rules),
            modes=len(self.modes.names()),
            provider=None if provider is None else provider.name,
        )

    async def handle(self, frame: Frame) -> None:
        if self._about_the_briefing(frame):
            return

        if isinstance(frame, Ping) and self.server is not None:
            # Liveness, and the one frame that needs nothing from the pipeline.
            await self.server.send(Pong(corr_id=frame.id))
            return

        if self.pipeline is None:
            log.warning("ipc.frame.early", type=getattr(frame, "type", "?"))
            return

        if isinstance(frame, CaptureStart):
            self._dictation = frame.payload.dictation
            self._start(self.pipeline.spoken(self._capture(), dictation=self._dictation))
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
        elif isinstance(frame, MicMute):
            self._muted = frame.payload.muted
            if self.speaker is not None:
                self.speaker.set_muted(self._muted)
        else:
            log.info("ipc.frame.ignored", type=getattr(frame, "type", "?"))

    def _about_the_briefing(self, frame: Frame) -> bool:
        """The two frames that are about the briefing, and nothing else.

        Separate from `handle` because neither is a request: one is the shell
        connecting and one is the user cutting Scout off, and both are answered
        before the pipeline exists -- a briefing on a start where the provider
        is missing is still a briefing.
        """
        if isinstance(frame, Hello):
            # The briefing happens on a connection rather than on a request,
            # and only on the first of a run: a shell restart must not repeat
            # it (F16 AC3).
            self._start(self._brief())
            return True
        if isinstance(frame, BriefingDismissed):
            # AC5: a key, a click or a command stops the speech at once.
            if self.speaker is not None:
                self.speaker.interrupt()
            log.info("briefing.dismissed")
            return True
        return False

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
            log.warning("briefing.failed", problem=str(error))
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

    async def close(self) -> None:
        """Stop anything still running, so shutdown does not leave a turn."""
        if self.pipeline is not None:
            self.pipeline.cancel(CancelledBy.SHELL)
        for task in list(self._turns):
            task.cancel()
        if self._turns:
            await asyncio.gather(*self._turns, return_exceptions=True)

    async def _send(self, frame: Frame) -> None:
        if self.server is not None:
            await self.server.send(frame)


def _plugin_folders(user_dir: Path) -> list[Path]:
    """Every folder to load plugins from: the shipped ones, then the user's.

    Both, in that order, and not one or the other. The first version stopped at
    the first folder that existed, and `paths.create()` makes the user's plugin
    folder on every start -- so on a real installation the shipped plugins were
    shadowed by an empty directory and the rule route had no rules at all. The
    only way to see that is to start the core and ask it what it loaded, which
    is why the smoke test that found it is worth more than the unit test that
    did not.

    Shipped first, so that `02-architecture.md`'s built-ins are in place before
    anything the user installed. What should happen when a user plugin declares
    a shipped plugin's id is T2.6's question -- third-party plugins are disabled
    by default, with an explicit enable step -- and is not decided here.
    """
    shipped = Path(__file__).resolve().parents[3] / "plugins"
    return [folder for folder in (shipped, user_dir) if folder.is_dir()]


def _capabilities(cache_dir: Path) -> Capabilities:
    """What this machine can do. Windows only, which is all v0.1 ships.

    `cache_dir` is where a screenshot is written: `06-data-model.md` §1 says
    the cache holds "screenshots awaiting a request" and is emptied on start,
    so the capability is told the folder rather than choosing one.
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
        log.warning("brain.unavailable", problem=str(error))
        return None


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


def _keys(action: str, provider: str) -> int:
    """Store or remove a provider key, in Credential Manager and nowhere else.

    The value is read with `getpass`, so it is never echoed to the terminal,
    never written to the settings file or the database, and never logged: the
    only things recorded are the reference and its length
    (`04-security-privacy.md` §2). Printed rather than logged, because somebody
    is watching the terminal for the answer.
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

        key = getpass.getpass(f"Paste the {kind} key (nothing is shown as you type): ").strip()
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
        log.warning("stt.unavailable", problem=str(error))
        return None


def _speaker() -> Speaker | None:
    """The voice, or None when it is not installed."""
    try:
        return Speaker(PiperTts())
    except SpeechError as error:
        log.warning("tts.unavailable", problem=str(error))
        return None


async def _until_stopped() -> None:
    """Wait for Ctrl+C, or for the shell to close the process."""
    stop = asyncio.Event()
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

    return parser.parse_args(argv)


def run(argv: Sequence[str] | None = None) -> int:
    """Run :func:`main` on a fresh event loop.

    Returns:
        The exit code to hand to the operating system.
    """
    return asyncio.run(main(argv))
