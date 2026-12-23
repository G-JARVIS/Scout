"""Finding and launching applications (T1.21).

`F6-open-and-search.md` §4.2: "`open_app` resolves a name through an alias
table and the Start-menu index, then launches it. An unknown name produces a
short reply naming what was not found, not a guess at a different
application."

**What "the Start-menu index" has to mean on Windows 11.** Scanning the Start
menu's folders for `.lnk` files is the obvious reading, and on this machine it
finds 138 shortcuts and **not one** of Notepad, Calculator or Terminal: those
are packaged (Store) applications, which have no shortcut file anywhere. A
shortcut-only index would miss most of what ships with Windows and a good deal
of what people install, and would do it silently — "I could not find an app
called Notepad" on a machine that plainly has Notepad.

So the index is the shell's own Applications folder (`shell:AppsFolder`), which
is what the Start menu itself lists: 204 entries here, packaged and desktop
applications together, each with the identifier Windows launches it by. The
`.lnk` scan stays as a fallback for the rare machine where the shell folder
cannot be read.

The matching is deliberately conservative. "A guess at a different
application" is the failure this is written to avoid: someone who says "open
teams" and gets Visual Studio because it scored highest has been handed
something they did not ask for, and the honest answer when nothing is close is
to say so.
"""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from rapidfuzz import fuzz

from scout.log import get_logger

__all__ = ["ALIASES", "AppEntry", "AppIndex", "WindowsApps"]

log = get_logger(__name__)

MATCH_FLOOR: Final = 0.82
"""How close a spoken name must be to an entry to count as that application.

Higher than the router's literal floor (0.75): a wrong word in a command is
usually still the right command, but a wrong application is the wrong program
opening on somebody's screen.
"""

APPS_FOLDER: Final = "shell:AppsFolder"

_SAFE_IDENTIFIER: Final = re.compile(r"^[A-Za-z0-9._!{}\\:\- ]+$")
"""What an application identifier may contain before it is passed to Explorer.

An allow-list, because the identifier comes from the shell rather than from the
user and should look like the shell's own identifiers; anything else means
something unexpected is in the list, and refusing is cheaper than wondering.

Measured on this machine, 13 of 202 entries in the shell's list fail it, and
every one is a documentation **link** rather than an application: "PostgreSQL
documentation" is `file://C:/Program Files/...`, "Git FAQs" is an `https://`
address. Those are filtered out of the index when it is built, which matters
beyond tidiness — an `open_app` that launched a `file://` entry would be a way
to open a `file:` URL through the one capability that has no scheme rule,
around the one that does (`04-security-privacy.md` §4).
"""

ALIASES: Final[dict[str, str]] = {
    # What people say, against what the application is called in the shell's
    # list. Spoken forms, not abbreviations: nobody says "vscode" out loud, and
    # Whisper writes what was said.
    "chrome": "Google Chrome",
    "google chrome": "Google Chrome",
    "edge": "Microsoft Edge",
    "firefox": "Firefox",
    "brave": "Brave",
    "code": "Visual Studio Code",
    "vs code": "Visual Studio Code",
    "visual studio code": "Visual Studio Code",
    "terminal": "Terminal",
    "powershell": "Windows PowerShell",
    "explorer": "File Explorer",
    "files": "File Explorer",
    "notepad": "Notepad",
    "calculator": "Calculator",
    "calc": "Calculator",
    "settings": "Settings",
    "spotify": "Spotify",
    "whatsapp": "WhatsApp",
    "word": "Word",
    "excel": "Excel",
    "teams": "Microsoft Teams",
    "outlook": "Outlook",
    "vlc": "VLC media player",
    "discord": "Discord",
    "steam": "Steam",
    "zoom": "Zoom Workplace",
}

_START_MENUS: Final = (
    # Per-user first: a user's own shortcut wins over a machine-wide one of the
    # same name, which is what their own Start menu does.
    Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
    Path(os.environ.get("PROGRAMDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
)


@dataclass(frozen=True, slots=True)
class AppEntry:
    """One application Windows knows how to start.

    Args:
        name: What the shell calls it, which is what the user sees.
        identifier: What Windows starts it by — an AppUserModelID for a
            packaged application, a path for everything else.
        packaged: Whether it needs Explorer to launch it.
    """

    name: str
    identifier: str
    packaged: bool = False

    @property
    def launchable(self) -> bool:
        return bool(_SAFE_IDENTIFIER.match(self.identifier))


@dataclass(frozen=True, slots=True)
class AppIndex:
    """Every application the shell lists, by folded name."""

    entries: dict[str, AppEntry] = field(default_factory=dict)

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(sorted(entry.name for entry in self.entries.values()))

    @classmethod
    def scan(cls) -> AppIndex:
        """Read the shell's Applications folder, falling back to shortcuts."""
        entries = _shell_apps()
        source = "shell"
        if not entries:
            entries = _shortcut_apps(_START_MENUS)
            source = "shortcuts"
        log.info("apps.indexed", count=len(entries), source=source)
        return cls(entries=entries)

    @classmethod
    def of(cls, entries: list[AppEntry]) -> AppIndex:
        """An index of given entries, for tests and for the fallback."""
        return cls(entries={entry.name.casefold(): entry for entry in entries})

    def find(self, spoken: str) -> AppEntry | None:
        """Resolve a spoken name to an application.

        Returns:
            The application, or None when nothing is close enough. Never a
            best guess (F6 §4.2).
        """
        wanted = ALIASES.get(spoken.casefold(), spoken).casefold().strip()
        if not wanted:
            return None

        exact = self.entries.get(wanted)
        if exact is not None:
            return exact

        # A name that begins with what was said: "word" finds "Word", and
        # "visual studio" finds "Visual Studio Code" when nothing is called
        # exactly that. Sorted so the shortest match wins rather than whichever
        # the dictionary happened to hold first.
        starting = sorted((name for name in self.entries if name.startswith(wanted)), key=len)
        if starting:
            return self.entries[starting[0]]

        best: tuple[float, AppEntry] | None = None
        for name, entry in self.entries.items():
            score = fuzz.ratio(wanted, name) / 100
            if score >= MATCH_FLOOR and (best is None or score > best[0]):
                best = (score, entry)
        return best[1] if best is not None else None


def _shell_apps() -> dict[str, AppEntry]:
    """Every application in `shell:AppsFolder`.

    Through COM rather than PowerShell: `Get-StartApps` would return the same
    list, and spawning a shell to read it would be both slower and a process
    Scout does not need to start.
    """
    try:
        from comtypes.client import CreateObject  # noqa: PLC0415 - COM init, not import-time
    except ImportError:  # pragma: no cover - the dependency is pinned
        return {}

    try:
        shell = CreateObject("Shell.Application")
        folder = shell.NameSpace(APPS_FOLDER)
        items = folder.Items()
        found: dict[str, AppEntry] = {}
        skipped: list[str] = []
        for index in range(items.Count):
            item = items.Item(index)
            name = str(item.Name).strip()
            identifier = str(item.Path).strip()
            if not name or not identifier:
                continue
            # A packaged application's identifier is an AppUserModelID, which
            # is not a path and has no extension.
            packaged = not Path(identifier).is_absolute()
            entry = AppEntry(name, identifier, packaged)
            if not entry.launchable:
                # A documentation link rather than an application. See
                # `_SAFE_IDENTIFIER`.
                skipped.append(name)
                continue
            found.setdefault(name.casefold(), entry)
    except OSError as error:
        log.warning("apps.shell_folder_unreadable", error=str(error))
        return {}
    if skipped:
        log.debug("apps.not_applications", count=len(skipped))
    return found


def _shortcut_apps(folders: tuple[Path, ...]) -> dict[str, AppEntry]:
    """Start-menu shortcuts, for a machine whose shell folder cannot be read."""
    found: dict[str, AppEntry] = {}
    for folder in folders:
        if not folder.is_dir():
            continue
        for path in folder.rglob("*.lnk"):
            found.setdefault(path.stem.casefold(), AppEntry(path.stem, str(path)))
    return found


class WindowsApps:
    """The `apps` capability: launch what the user named."""

    def __init__(self, index: AppIndex | None = None) -> None:
        self._index = index

    @property
    def index(self) -> AppIndex:
        if self._index is None:
            self._index = AppIndex.scan()
        return self._index

    def resolve(self, name: str) -> AppEntry | None:
        return self.index.find(name)

    async def launch(self, name: str) -> str:
        """Start an application. Returns the name it is listed under.

        Raises:
            LookupError: Nothing close enough was found. The plugin turns this
                into a reply naming what was not found (F6 §4.2).
            OSError: Windows would not start it.
        """
        entry = self.resolve(name)
        if entry is None:
            raise LookupError(name)
        if not entry.launchable:
            raise OSError(f"{entry.name} has an identifier Scout will not pass on")

        await asyncio.to_thread(_start, entry)
        log.info("apps.launched", app=entry.name, packaged=entry.packaged)
        return entry.name


def _start(entry: AppEntry) -> None:
    if not entry.packaged:
        # What Explorer does with a double click: the shortcut or executable
        # decides what runs, with the user's own rights and nothing elevated.
        os.startfile(entry.identifier)  # noqa: S606 - a path from the shell's own app list
        return

    # A packaged application is started through Explorer by its identifier.
    # Fixed argument list, no shell, and the identifier has already been
    # checked against `_SAFE_IDENTIFIER`.
    explorer = Path(os.environ.get("WINDIR", "C:/Windows")) / "explorer.exe"
    completed = subprocess.run(  # noqa: S603 - fixed arguments, shell=False, identifier validated
        [str(explorer), f"{APPS_FOLDER}\\{entry.identifier}"],
        check=False,
        capture_output=True,
        shell=False,
        timeout=10,
    )
    # Explorer returns 1 even when it has launched the application, so its exit
    # code says nothing and is deliberately not checked. A failure surfaces as
    # the application simply not appearing, which is the same thing the user
    # sees when they click it in the Start menu.
    log.debug("apps.explorer_returned", code=completed.returncode)
