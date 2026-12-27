"""The user's files, inside the folders they granted (F19, T3.9, T3.10).

`F19-files.md` §6: "The folder check is in the capability, not in the plugin."
Everything that takes a path takes it through `GrantedFolders.admit`, which
follows it to where it really is before asking whether Scout may go there.

Looking and changing are two classes, so that a plugin granted one does not
hold the other.
"""

from __future__ import annotations

import asyncio
import ctypes
import heapq
import os
import re
import stat
import time
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any, Final, TypeVar

from scout.capabilities.system import _com
from scout.log import get_logger
from scout.sdk.context import FileProblemError

__all__ = [
    "Changed",
    "FileProblemError",
    "Found",
    "FoundFile",
    "GrantedFolders",
    "WindowsFileChanges",
    "WindowsFiles",
    "is_program",
    "local_address",
    "usual_folders",
]

log = get_logger(__name__)

T = TypeVar("T")

MOST_FOUND: Final = 10
FIND_SECONDS: Final = 8.0
"""Inside the plugin's 10 s, with room left to say so (F19 §4.2)."""

LONGEST_NAME: Final = 255

SMALL_WORDS: Final = frozenset(
    {
        "a", "an", "the", "my", "our", "file", "files", "document", "folder", "named", "called",
        "please", "wala", "wali", "wale", "mera", "meri", "mere", "ka", "ki", "ke", "ko", "woh",
        "wo", "yeh", "ye",
    }
)  # fmt: skip
"""Words that say a file is meant, not which."""

PROGRAM_KINDS: Final = frozenset(
    {
        ".appinstaller", ".application", ".appref-ms", ".appx", ".appxbundle", ".bat", ".chm",
        ".cmd", ".com", ".cpl", ".diagcab", ".dll", ".exe", ".gadget", ".hlp", ".hta", ".img",
        ".inf", ".ins", ".iso", ".isp", ".jar", ".job", ".js", ".jse", ".library-ms", ".lnk",
        ".msc", ".msi", ".msix", ".msixbundle", ".msp", ".mst", ".pif", ".ps1", ".psd1",
        ".psm1", ".py", ".pyc", ".pyw", ".pyz", ".reg", ".scf", ".scr", ".sct", ".search-ms",
        ".settingcontent-ms", ".sh", ".sys", ".theme", ".url", ".vb", ".vbe", ".vbs", ".vhd",
        ".vhdx", ".website", ".ws", ".wsc", ".wsf", ".wsh", ".xll",
    }
)  # fmt: skip
"""Files that do something when opened: programs, scripts, installers, shortcuts,
and disk images that Windows mounts. Windows' own list is asked as well."""

RESERVED: Final = re.compile(
    r"(con|prn|aux|nul|conin\$|conout\$|com[0-9¹²³]|lpt[0-9¹²³])(\..*)?", re.I
)
"""Names that are a device in every folder."""

KNOWN_FOLDERS: Final = (
    "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",  # Documents
    "{374DE290-123F-4565-9164-39C4925E467B}",  # Downloads
    "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",  # Desktop
)

IN_USE: Final = frozenset({32, 33})
"""ERROR_SHARING_VIOLATION and ERROR_LOCK_VIOLATION."""
OTHER_DRIVE: Final = 17
OTHER_DRIVE_SAID: Final = "I cannot move a file to another drive."
NO_PROGRAM: Final = 1155


@dataclass(frozen=True, slots=True)
class FoundFile:
    path: Path
    folder: str
    """The folder as the user knows it: `Downloads`, or `Documents\\college`."""


@dataclass(frozen=True, slots=True)
class Found:
    files: tuple[FoundFile, ...]
    total: int
    finished: bool
    """False when time ran out, so there may be more."""


@dataclass(frozen=True, slots=True)
class Changed:
    was: Path
    now: Path


def usual_folders() -> tuple[Path, ...]:
    """Documents, Downloads and Desktop, wherever Windows keeps them."""
    shell32, ole32 = ctypes.WinDLL("shell32"), ctypes.WinDLL("ole32")
    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    found: list[Path] = []
    for known in KNOWN_FOLDERS:
        identifier = (ctypes.c_byte * 16)()
        ole32.CLSIDFromString(ctypes.c_wchar_p(known), ctypes.byref(identifier))
        where = ctypes.c_wchar_p()
        if shell32.SHGetKnownFolderPath(ctypes.byref(identifier), 0, None, ctypes.byref(where)):
            continue
        if where.value:
            found.append(Path(where.value))
        ole32.CoTaskMemFree(where)
    return tuple(found)


def local_address(text: str) -> bool:
    """Whether this is a whole path on one of this computer's own drives.

    Not `\\\\server\\share`, not `\\\\?\\`, not `C:notes.txt`, and no second
    colon, which names a hidden stream inside a file.
    """
    path = PureWindowsPath(text)
    return (
        re.fullmatch(r"[A-Za-z]:", path.drive) is not None
        and path.root == "\\"
        and ":" not in text[2:]
        and text.isprintable()
    )


def is_program(path: Path) -> bool:
    """Whether opening this file would run something (F19 §4.4)."""
    kind = path.suffix.casefold()
    runs = os.environ.get("PATHEXT", "").casefold().split(";")
    if kind in PROGRAM_KINDS or (kind and kind in runs):
        return True
    dangerous = ctypes.WinDLL("shlwapi").AssocIsDangerous
    dangerous.argtypes = [ctypes.c_wchar_p]
    return bool(kind and dangerous(kind))


class GrantedFolders:
    """The only places Scout may look. The core changes them; no plugin holds this."""

    def __init__(
        self,
        chosen: Sequence[str] | None,
        *,
        private: Sequence[Path],
        usual: Callable[[], Sequence[Path]] = usual_folders,
    ) -> None:
        self._chosen = chosen
        self._private = tuple(private)
        self._usual = usual

    def choose(self, chosen: Sequence[str] | None) -> None:
        """Use these folders from now on. None is the usual ones."""
        self._chosen = chosen

    def roots(self) -> tuple[Path, ...]:
        """Where each granted folder really is, leaving out any that is gone."""
        chosen = self._usual() if self._chosen is None else [Path(text) for text in self._chosen]
        found: list[Path] = []
        for folder in chosen:
            try:
                real = folder.resolve(strict=True)
            except (OSError, ValueError) as error:
                log.debug("files.folder_unavailable", error=type(error).__name__)
                continue
            if local_address(str(real)) and real.is_dir() and real not in found:
                found.append(real)
        return tuple(found)

    def admit(self, text: str) -> Path:
        """Where this path really is, if Scout may go there.

        Raises:
            FileProblemError: `not_allowed`, or `missing` for somewhere allowed.
        """
        if not local_address(text):
            raise self._outside()
        try:
            real = Path(text).resolve(strict=True)
        except (OSError, ValueError) as error:
            # Said to be missing only where the user let Scout look: whether a
            # file exists anywhere else is not Scout's to tell.
            if self._holds(Path(text).resolve()):
                raise FileProblemError("missing", "That file is not there any more.") from error
            raise self._outside() from error
        if not self._holds(real):
            raise self._outside()
        return real

    def exactly(self, text: str) -> Path:
        """`admit`, for a path the user is shown: it has to be the real one."""
        real = self.admit(text)
        if os.path.normcase(text) != os.path.normcase(real):
            raise FileProblemError(
                "not_its_address",
                "That address leads somewhere else, so I would be asking about the wrong file.",
            )
        return real

    def folder(self, name: str) -> Path:
        """A folder by its address, or a granted one by its name."""
        for root in self.roots():
            if root.name.casefold() == name.strip().casefold():
                return root
        real = self.admit(name)
        if not real.is_dir():
            raise FileProblemError("not_a_folder", "That is not a folder.")
        return real

    def private(self) -> tuple[Path, ...]:
        """Scout's own folders, wherever they are: never reachable (F19 §6)."""
        return tuple(own.resolve() for own in self._private)

    def label(self, folder: Path) -> str:
        for root in self.roots():
            if folder.is_relative_to(root):
                return str(PureWindowsPath(root.name, folder.relative_to(root)))
        return folder.name

    def _holds(self, real: Path) -> bool:
        return (
            local_address(str(real))
            and any(real.is_relative_to(root) for root in self.roots())
            and not any(real.is_relative_to(own) for own in self.private())
        )

    def _outside(self) -> FileProblemError:
        names = " or ".join(root.name for root in self.roots()) or "any folder yet"
        return FileProblemError("not_allowed", f"I may only use files in {names}.")


class WindowsFiles:
    """The `files` capability: find and open."""

    def __init__(
        self,
        folders: GrantedFolders,
        *,
        opener: Callable[[Path], object] | None = None,
        seconds: float = FIND_SECONDS,
    ) -> None:
        self._folders = folders
        self._opener = opener or _open_with_its_program
        self._seconds = seconds

    async def folders(self) -> tuple[Path, ...]:
        return await asyncio.to_thread(self._folders.roots)

    async def find(self, query: str, folder: str | None = None) -> Found:
        """Files whose name holds every word of the query, newest first."""
        return await asyncio.to_thread(self._find, query, folder)

    async def open(self, path: str) -> FoundFile:
        """Open one file with the program Windows has for it."""
        return await asyncio.to_thread(self._open, path)

    async def objection(self, arguments: Mapping[str, Any], *, changes: bool) -> str | None:
        """Why a call with these arguments could not work, before the user is asked.

        The core asks this, not a plugin: F19 §4.6 wants a name that is taken
        said instead of asked about, and a plugin's own code does not run
        before the user has said yes.
        """

        def look() -> str | None:
            try:
                path = str(arguments.get("path", ""))
                if changes:
                    source = _a_file(self._folders.exactly(path))
                    _target(self._folders, source, arguments)
                else:
                    _openable(self._folders.exactly(path))
            except FileProblemError as problem:
                return str(problem)
            return None

        return await asyncio.to_thread(look)

    def _find(self, query: str, folder: str | None) -> Found:
        words = [word for word in _folded(query).split() if word not in SMALL_WORDS]
        if not words:
            raise FileProblemError("no_words", "Tell me part of the file's name.")
        roots = (self._folders.folder(folder),) if folder else self._folders.roots()

        until = time.monotonic() + self._seconds
        found: dict[str, float] = {}
        finished = True
        private = self._folders.private()
        waiting = [str(root) for root in roots]
        while waiting:
            if time.monotonic() >= until:
                finished = False
                break
            folder_path = waiting.pop()
            if Path(folder_path) in private:
                continue
            folders, files = _look_in(folder_path, words)
            waiting.extend(folders)
            found.update(files)
        newest = heapq.nlargest(MOST_FOUND, found, key=lambda path: found[path])
        log.info("files.searched", found=len(found), finished=finished)
        return Found(
            files=tuple(
                FoundFile(path, self._folders.label(path.parent)) for path in map(Path, newest)
            ),
            total=len(found),
            finished=finished,
        )

    def _open(self, text: str) -> FoundFile:
        path = _openable(self._folders.admit(text))
        try:
            self._opener(path)
        except OSError as error:
            raise _said(error) from error
        log.info("files.opened", kind_known=bool(path.suffix))
        return FoundFile(path, self._folders.label(path.parent))


class WindowsFileChanges:
    """The `file_changes` capability: move, rename, and the Recycle Bin.

    The Guard has asked by the time one of these runs. The check is made again
    here, because an answer takes time and a folder can become a link in it.
    """

    def __init__(
        self, folders: GrantedFolders, *, recycler: Callable[[Path], object] | None = None
    ) -> None:
        self._folders = folders
        self._recycler = recycler or _to_the_bin

    async def rename(self, path: str, new_name: str) -> Changed:
        return await asyncio.to_thread(self._change, path, {"new_name": new_name})

    async def move(self, path: str, folder: str) -> Changed:
        return await asyncio.to_thread(self._change, path, {"folder": folder})

    async def recycle(self, path: str) -> Path:
        """Send one file to the Recycle Bin. It stays if Windows cannot."""
        return await asyncio.to_thread(self._recycle, path)

    def _change(self, text: str, arguments: Mapping[str, Any]) -> Changed:
        source = _a_file(self._folders.exactly(text))
        target = _target(self._folders, source, arguments)
        if target is None:
            raise FileProblemError("bad_name", "Tell me where the file should go.")
        try:
            # On Windows this neither overwrites nor copies across drives.
            source.rename(target)
        except OSError as error:
            raise _said(error) from error
        log.info("files.moved")
        return Changed(was=source, now=target)

    def _recycle(self, text: str) -> Path:
        path = _a_file(self._folders.exactly(text))
        try:
            self._recycler(path)
        except FileProblemError:
            raise
        except OSError as error:
            raise _said(error) from error
        log.info("files.recycled")
        return path


def _look_in(folder: str, words: Sequence[str]) -> tuple[list[str], dict[str, float]]:
    """The folders in this one, and the files with every word in their name.

    Links are not followed, in or out, and what Windows hides stays hidden. The
    name is looked at first: it is the cheap question, and most files stop there.
    Addresses stay plain text, since all but ten are thrown away.
    """
    folders: list[str] = []
    files: dict[str, float] = {}
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                inside = entry.is_dir()
                if not inside:
                    name = _folded(entry.name)
                    if not all(word in name for word in words):
                        continue
                if entry.is_symlink() or entry.is_junction() or _hidden(entry):
                    continue
                if inside:
                    folders.append(entry.path)
                else:
                    files[entry.path] = entry.stat().st_mtime
    except OSError as error:
        # A folder Windows will not list is one the user cannot see into either.
        log.debug("files.folder_unreadable", error=type(error).__name__)
    return folders, files


def _folded(text: str) -> str:
    if text.isascii():
        return text.lower()
    return unicodedata.normalize("NFKC", text).casefold()


def _hidden(entry: os.DirEntry[str]) -> bool:
    attributes = entry.stat(follow_symlinks=False).st_file_attributes
    return bool(attributes & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM))


def _a_file(path: Path) -> Path:
    if not path.is_file():
        raise FileProblemError("not_a_file", "That is a folder, and I only work with files.")
    return path


def _openable(path: Path) -> Path:
    if is_program(_a_file(path)):
        raise FileProblemError(
            "is_a_program", "That file is a program or a shortcut to one, so I will not open it."
        )
    return path


def _target(folders: GrantedFolders, source: Path, arguments: Mapping[str, Any]) -> Path | None:
    """Where a change would put the file, if it may go there and nothing is there."""
    if "new_name" in arguments:
        target = source.with_name(_checked_name(str(arguments["new_name"]), source))
    elif "folder" in arguments:
        folder = folders.exactly(str(arguments["folder"]))
        if not folder.is_dir():
            raise FileProblemError("not_a_folder", "That is not a folder.")
        if folder.drive.casefold() != source.drive.casefold():
            raise FileProblemError("other_drive", OTHER_DRIVE_SAID)
        target = folder / source.name
    else:
        return None
    if target == source and target.name != source.name:
        return target  # Only the capitals change.
    if os.path.lexists(target):
        raise FileProblemError(
            "exists", f"There is already a file called {target.name} there, so I left it alone."
        )
    return target


def _checked_name(name: str, source: Path) -> str:
    if (
        not name.isprintable()  # Includes the marks that show a name backwards.
        or not name.strip()
        or len(name) > LONGEST_NAME
        or re.search(r'[<>:"/\\|?*]', name)
        or name != name.rstrip(" .")
        or RESERVED.fullmatch(name)
    ):
        raise FileProblemError("bad_name", "Windows does not allow that as a file name.")
    if Path(name).suffix.casefold() != source.suffix.casefold():
        ending = f"end in {source.suffix}" if source.suffix else "have no ending"
        raise FileProblemError(
            "other_kind", f"The new name has to {ending}, as it does now, or it may not open."
        )
    return name


def _said(error: OSError) -> FileProblemError:
    """A Windows error as one sentence (F19 §4.10)."""
    code = error.winerror
    if isinstance(error, FileExistsError):
        return FileProblemError("exists", "There is already a file with that name there.")
    if isinstance(error, FileNotFoundError):
        return FileProblemError("missing", "That file is not there any more.")
    if code in IN_USE:
        return FileProblemError("in_use", "That file is open in another program.")
    if code == OTHER_DRIVE:
        return FileProblemError("other_drive", OTHER_DRIVE_SAID)
    if code == NO_PROGRAM:
        return FileProblemError("no_program", "Windows has no program for that kind of file.")
    return FileProblemError("windows_refused", "Windows would not let me do that.")


def _open_with_its_program(path: Path) -> None:
    os.startfile(path)  # noqa: S606 - a document in a granted folder, never a program


def _to_the_bin(path: Path) -> None:
    with _com():
        from scout.capabilities.recycle import (  # noqa: PLC0415 - comtypes, as `_com` says
            NotRecycledError,
            recycle,
        )

        try:
            recycle(path)
        except NotRecycledError as error:
            log.info("files.not_recycled", why=error)
            raise FileProblemError(
                "not_recycled", "Windows could not put that in the Recycle Bin, so I left it."
            ) from error
