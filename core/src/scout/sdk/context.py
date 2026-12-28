"""What a tool is given, and what it is not (T1.13).

`02-architecture.md` §4 states the rule this module exists to keep:

> `ctx` carries only the APIs the granted permissions allow — an ungranted API
> is **absent, not merely refused**.

Absent matters. A refused API is a call a plugin can make and handle; an absent
one is an `AttributeError` the plugin author sees the first time they run their
tool, before any user has granted anything. It also means a plugin that was
granted `apps.launch` and nothing else has no object through which to open a
browser, read a clipboard or type a key — not a disabled one, none at all.

The capabilities themselves are written in the core (T1.21 to T1.24), not in
the plugins, so that each thing Scout can do to a Windows machine has one
implementation that gets reviewed once. A plugin is phrases, a manifest and a
few lines that call them.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Final, NoReturn, Protocol, runtime_checkable

__all__ = [
    "SCOPES",
    "AimedKeyboard",
    "Automation",
    "BrowserProblemError",
    "Capabilities",
    "ChangedFile",
    "Context",
    "FileChanges",
    "FileLine",
    "FileProblemError",
    "Files",
    "FoundFiles",
    "Memories",
    "MemoryLine",
    "Modes",
    "PermissionDeniedError",
    "Preview",
    "Screen",
    "Shot",
    "TaskLine",
    "Tasks",
    "WindowChangedError",
    "context_for",
]

SCOPES: Final = (
    "apps.launch",
    "browser.open",
    "browser.automate",
    "system.audio",
    "system.display",
    "system.power",
    "clipboard.read",
    "clipboard.write",
    "screen.capture",
    "keyboard.type",
    "notify",
    "memory.read",
    "memory.write",
    "tasks",
    "modes",
)
"""The permission scopes from `02-architecture.md` §4, less the parameterised
ones (`fs.read:<folder>`, `fs.write:<folder>`, `net:<domain>`), which carry a
target and are checked by the Guard against that target.

`modes` is the one scope not in that list (T2.3). Workspace modes are F11 and
the design spec names no scope for them; a mode starts other tools, so the
plugin that starts it needs an API of its own, and a scope is how every other
API on `ctx` is reached. F10 §12 asks whether a plugin may declare a scope the
spec does not list: this is Scout's own, added here rather than left to a
plugin to invent."""

#: Which scope puts which attribute on the context. A scope with no entry grants
#: no API of its own — `notify` and `memory.*` arrive with their features.
SCOPE_ATTRIBUTES: Final[dict[str, tuple[str, ...]]] = {
    "apps.launch": ("apps",),
    "browser.open": ("browser",),
    # F20: a window of Scout's own, which `browser.open` does not reach.
    "browser.automate": ("automation",),
    # Media keys are part of what `system.audio` grants: a plugin that may set
    # the volume may also pause what is playing, and splitting them would mean
    # a scope nobody would ever grant separately.
    "system.audio": ("audio", "media"),
    "system.display": ("display",),
    "system.power": ("power",),
    "clipboard.read": ("clipboard",),
    "clipboard.write": ("clipboard",),
    "screen.capture": ("screen",),
    "keyboard.type": ("keyboard",),
    "modes": ("modes",),
    # F14. The scope is in the design spec's list; the API behind it is T2.15's,
    # and it is the store rather than the operating system -- which is why a
    # plugin gets one here instead of opening the database itself.
    "tasks": ("tasks",),
    # F15. Both scopes reach one object, as `clipboard.read` and
    # `clipboard.write` do: what a tool may do with it is decided by the
    # permissions it declares, which the Guard checks before it runs.
    "memory.read": ("memory",),
    "memory.write": ("memory",),
    # F19. The folders are the user's choice, made in settings after the plugin
    # was approved, so the scope says "granted" and the core knows which. Two
    # objects, unlike the clipboard's one: a plugin that may look at files has
    # nothing in its hands that could move one.
    "fs.read:granted": ("files",),
    "fs.write:granted": ("file_changes",),
}


class PermissionDeniedError(AttributeError):
    """A capability was asked for that the plugin was not granted.

    Not named `PermissionError`: that is a built-in, and it means something else
    entirely (the filesystem said no).

    An `AttributeError`, because that is what reaching for an API that is not
    there has to raise -- `hasattr` and every library that uses it depend on
    it. Its own class as well, so the host can tell a plugin that asked for
    something it was not granted from a plugin with an ordinary bug, and say
    which scope is missing instead of the word "AttributeError" (T2.2).
    """


class WindowChangedError(Exception):
    """The window the user was asked about is not in front any more, so nothing
    was typed. A plugin that types catches this and says so."""


class FileProblemError(OSError):
    """Something about a file that the user should hear, in one sentence.

    `code` is short and machine-readable; the message never holds an address.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


ENDS_A_TASK: Final = frozenset({"window_closed", "sign_in", "no_edge"})
"""Why a task in the browser stops at once rather than trying something else."""


class BrowserProblemError(Exception):
    """A step in Scout's browser that will not be done, said for the user."""

    def __init__(self, message: str, *, code: str = "browser") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class Preview:
    """What the question about a browser step says, or why it is not asked (F20)."""

    site: str = ""
    fields: tuple[tuple[str, str], ...] = ()
    """The final value of every field of a form that would be sent."""
    objection: str | None = None
    code: str = "browser"


class Automation(Protocol):
    """Scout's own browser window (`browser.automate`)."""

    async def preview(self, tool: str, arguments: Mapping[str, object]) -> Preview: ...
    async def act(self, tool: str, arguments: Mapping[str, object]) -> str: ...
    async def close(self) -> None: ...
    async def forget(self) -> bool: ...


@runtime_checkable
class Apps(Protocol):
    async def launch(self, name: str) -> str: ...


@runtime_checkable
class Browser(Protocol):
    async def open(self, url: str) -> None: ...


@runtime_checkable
class Audio(Protocol):
    async def volume(self) -> int: ...
    async def set_volume(self, percent: int) -> None: ...


@runtime_checkable
class Media(Protocol):
    async def press(self, key: str) -> None: ...


@runtime_checkable
class Display(Protocol):
    async def brightness(self) -> int: ...
    async def set_brightness(self, percent: int) -> None: ...


@runtime_checkable
class Power(Protocol):
    async def lock(self) -> None: ...
    async def shutdown(self, delay_seconds: int) -> None: ...
    async def restart(self, delay_seconds: int) -> None: ...


@runtime_checkable
class Keyboard(Protocol):
    async def type_text(self, text: str) -> None: ...


@runtime_checkable
class AimedKeyboard(Keyboard, Protocol):
    """A keyboard that can type into one window and no other.

    The host's to use, not a plugin's: when a question is put to the user it
    notes which window was in front, and the answer types only there.
    """

    async def front(self) -> int: ...
    async def type_into(self, window: int, text: str) -> None: ...


@runtime_checkable
class Clipboard(Protocol):
    async def read(self) -> str: ...
    async def write(self, text: str) -> None: ...


@runtime_checkable
class Shot(Protocol):
    """A screenshot on disk. `scout.capabilities.screen.Shot` is the real one."""

    @property
    def path(self) -> Path: ...
    @property
    def width(self) -> int: ...
    @property
    def height(self) -> int: ...
    @property
    def title(self) -> str: ...
    @property
    def scope(self) -> str: ...


@runtime_checkable
class Screen(Protocol):
    """The active window's title and a picture of it (F12)."""

    async def title(self) -> str: ...
    async def capture(self, scope: str = "window") -> Shot: ...
    async def discard(self, shot: Shot) -> None: ...


@runtime_checkable
class TaskLine(Protocol):
    """One row of `tasks`, as a plugin reads it. `scout.store.models.Task` is
    the real one; a plugin only ever sees these four fields."""

    @property
    def id(self) -> str: ...
    @property
    def title(self) -> str: ...
    @property
    def remind_at(self) -> datetime | None: ...
    @property
    def status(self) -> str: ...


@runtime_checkable
class MemoryLine(Protocol):
    """One row of `memories`, as a plugin reads it (F15)."""

    @property
    def id(self) -> str: ...
    @property
    def kind(self) -> str: ...
    @property
    def content(self) -> str: ...
    @property
    def importance(self) -> int: ...
    @property
    def pinned(self) -> bool: ...


@runtime_checkable
class Memories(Protocol):
    """What Scout remembers (F15).

    `remember` raises when the content reads as a credential: a memory is read
    back into the brain's prompt on later turns, so a saved key is a key that
    leaves the machine. The plugin catches it and says so (§6, T2.19).
    """

    async def remember(
        self, content: str, *, kind: str = "fact", importance: int = 3
    ) -> MemoryLine: ...
    async def recall(self, query: str, *, limit: int = 5) -> Sequence[MemoryLine]: ...
    async def forget(self, memory_id: str) -> bool: ...
    async def forget_recent(self, within: timedelta) -> int: ...


@runtime_checkable
class Tasks(Protocol):
    """Tasks and reminders (F14). `add` resolves the time it is given and
    answers with the row: a `remind_at` of None after a time was asked for is
    a time Scout could not read, which §4.3 says to report rather than guess."""

    @property
    def zone(self) -> str: ...
    def now(self) -> datetime: ...
    async def add(
        self,
        title: str,
        *,
        notes: str | None = None,
        due_at: str | None = None,
        remind_at: str | None = None,
    ) -> TaskLine: ...
    # A sequence rather than a list: a plugin only reads it, and `list` is
    # invariant, so a capability returning the store's own rows would not fit a
    # protocol written in terms of this one.
    async def listed(self, status: str = "open") -> Sequence[TaskLine]: ...
    async def complete(self, task_id: str) -> TaskLine | None: ...
    async def cancel(self, task_id: str) -> TaskLine | None: ...


@runtime_checkable
class FileLine(Protocol):
    """One file, as a plugin reads it (F19)."""

    @property
    def path(self) -> Path: ...
    @property
    def folder(self) -> str: ...


@runtime_checkable
class FoundFiles(Protocol):
    @property
    def files(self) -> Sequence[FileLine]: ...
    @property
    def total(self) -> int: ...
    @property
    def finished(self) -> bool: ...


@runtime_checkable
class ChangedFile(Protocol):
    @property
    def was(self) -> Path: ...
    @property
    def now(self) -> Path: ...


@runtime_checkable
class Files(Protocol):
    """Looking at files in the folders the user granted (F19).

    Every method raises `FileProblemError` for a file it may not or cannot use.
    """

    async def folders(self) -> Sequence[Path]: ...
    async def find(self, query: str, folder: str | None = None) -> FoundFiles: ...
    async def open(self, path: str) -> FileLine: ...
    async def objection(self, arguments: Mapping[str, Any], *, changes: bool) -> str | None: ...


@runtime_checkable
class FileChanges(Protocol):
    """Changing them, one at a time, after the Guard has asked."""

    async def rename(self, path: str, new_name: str) -> ChangedFile: ...
    async def move(self, path: str, folder: str) -> ChangedFile: ...
    async def recycle(self, path: str) -> Path: ...


@runtime_checkable
class Modes(Protocol):
    """Workspace modes (F11). `start` returns a line for the user to hear."""

    async def start(self, name: str, minutes: int | None = None) -> tuple[bool, str]: ...
    async def stop(self) -> str: ...
    def names(self) -> list[str]: ...
    @property
    def active(self) -> str | None: ...


@dataclass(frozen=True, slots=True)
class Capabilities:
    """Everything the core can do, before permissions narrow it down.

    Held in one object so that the thing a test fakes and the thing production
    builds are the same shape.
    """

    apps: Apps | None = None
    browser: Browser | None = None
    audio: Audio | None = None
    media: Media | None = None
    display: Display | None = None
    power: Power | None = None
    keyboard: Keyboard | None = None
    clipboard: Clipboard | None = None
    screen: Screen | None = None
    modes: Modes | None = None
    tasks: Tasks | None = None
    memory: Memories | None = None
    files: Files | None = None
    file_changes: FileChanges | None = None
    automation: Automation | None = None


class Context:
    """The `ctx` a tool is handed.

    Attributes exist only for granted scopes, so `ctx.audio` raises
    `AttributeError` in a plugin that was not granted `system.audio`. The
    message says which permission is missing, because a plugin author reading
    a traceback should not have to guess.

    The capabilities are annotated below for the type checker's benefit, which
    is a deliberate and visible compromise: a type checker cannot express
    "present only when granted", so a plugin's `ctx.audio` type-checks whether
    or not that plugin was granted `system.audio`, and the runtime is what
    enforces it. Annotating them is still worth it — a plugin author gets
    `set_volume` checked against the real signature — and the alternative
    (nothing annotated) makes every attribute on `ctx` untyped, which hides
    real mistakes to prevent one the tests already cover.
    """

    apps: Apps
    browser: Browser
    automation: Automation
    audio: Audio
    media: Media
    display: Display
    power: Power
    keyboard: Keyboard
    clipboard: Clipboard
    screen: Screen
    modes: Modes
    tasks: Tasks
    memory: Memories
    files: Files
    file_changes: FileChanges

    def __init__(
        self,
        *,
        plugin: str,
        granted: frozenset[str],
        capabilities: Capabilities,
        untrusted: bool = False,
    ) -> None:
        self.plugin = plugin
        self.granted = granted
        #: Whether this turn has seen untrusted content (T1.15). A tool that
        #: acts differently when it has is the exception, not the rule: the
        #: Guard is what stops the call. It is here so a tool that builds a
        #: prompt of its own can pass it along.
        self.untrusted = untrusted
        self._capabilities = capabilities
        for scope in granted:
            for attribute in SCOPE_ATTRIBUTES.get(scope, ()):
                value = getattr(capabilities, attribute, None)
                if value is not None:
                    object.__setattr__(self, attribute, value)

    def __getattr__(self, name: str) -> NoReturn:
        """Only reached for an attribute that was not granted."""
        needed = sorted(
            scope for scope, attributes in SCOPE_ATTRIBUTES.items() if name in attributes
        )
        if needed:
            raise PermissionDeniedError(
                f"{self.plugin} has no {name} API: it was not granted {' or '.join(needed)}"
            )
        raise AttributeError(f"{type(self).__name__!r} object has no attribute {name!r}")

    def grants(self, scope: str) -> bool:
        return scope in self.granted


def context_for(
    plugin: str,
    permissions: list[str] | frozenset[str],
    capabilities: Capabilities,
    *,
    untrusted: bool = False,
) -> Context:
    """Build a context from a manifest's `permissions` list.

    Unknown scopes are kept rather than dropped: `net:youtube.com` and
    `fs.read:Documents` are real permissions the Guard checks against a target,
    and silently losing one here would turn a permission the user approved into
    a permission nobody enforces.
    """
    return Context(
        plugin=plugin,
        granted=frozenset(permissions),
        capabilities=capabilities,
        untrusted=untrusted,
    )
