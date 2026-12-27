"""Sending one file to the Recycle Bin, or not deleting it at all (T3.10).

`04-security-privacy.md` §4: "Deletes go to the Recycle Bin only". Windows does
not promise that. Asked to recycle a file it cannot -- one on a network drive,
one too large for the bin -- it deletes it for good, and with its questions
turned off it does so silently.

So two things have to be certain first. The bin of that drive has to be on and
have room to spare, which Scout reads for itself: Windows says "this will be
recycled" of a file larger than the bin and then destroys it, as T3.10 found
with a file of its own. And `IFileOperation`, which says what it is about to do
before doing it, has to say so too. Where either is in doubt the file stays.

Import this module inside the worker thread that uses it: comtypes initialises
COM for the thread that first imports it.
"""

from __future__ import annotations

import ctypes
import importlib
import winreg
from collections.abc import Mapping
from ctypes import HRESULT, POINTER, WinDLL, byref, c_void_p, c_wchar_p
from ctypes.wintypes import BOOL, DWORD, HWND, LPCWSTR, UINT
from pathlib import Path
from typing import Any, ClassVar, Final

__all__ = ["NotRecycledError", "has_room", "recycle"]

comtypes: Any = importlib.import_module("comtypes")
"""Untyped on purpose: it builds most of its names when it is imported, and what
types it has describe none of them."""

COMMETHOD, GUID = comtypes.COMMETHOD, comtypes.GUID

FILE_OPERATION: Final = GUID("{3AD05575-8857-4850-9277-11B85BDB8E09}")

FLAGS: Final = (
    0x0004  # FOF_SILENT: no progress window
    | 0x0010  # FOF_NOCONFIRMATION: the Guard has asked already
    | 0x0400  # FOF_NOERRORUI: an error is Scout's to report
    | 0x0040  # FOF_ALLOWUNDO
    | 0x00080000  # FOFX_RECYCLEONDELETE
    | 0x00100000  # FOFX_EARLYFAILURE
)

WILL_BE_RECYCLED: Final = 0x80
"""TSF_DELETE_RECYCLE_IF_POSSIBLE. Absent when the file would be destroyed."""

BIN_SETTINGS: Final = r"Software\Microsoft\Windows\CurrentVersion\Explorer\BitBucket\Volume"
POLICIES: Final = r"Software\Microsoft\Windows\CurrentVersion\Policies\Explorer"

OK: Final = 0
ABORT: Final = -2147467260
"""E_ABORT, as the signed number COM returns."""


class NotRecycledError(OSError):
    """The file is where it was."""


def has_room(size: int, volume: Mapping[str, object], policies: Mapping[str, object]) -> bool:
    """Whether a file of this size is certain to fit in a drive's bin.

    Args:
        size: In bytes.
        volume: The drive's own settings, which Windows writes once its bin has
            been used. Without them the size of the bin is not known.
        policies: An administrator's, which override the drive's.
    """
    capacity = volume.get("MaxCapacity")
    if not isinstance(capacity, int) or volume.get("NukeOnDelete") != 0:
        return False
    if policies.get("NoRecycleFiles") or "RecycleBinSize" in policies:
        return False
    # Half, because the figure is in megabytes and what Windows counts against
    # it is not written down anywhere.
    return size * 2 <= capacity * 1024 * 1024


def _values(hive: int, key: str) -> dict[str, object]:
    try:
        with winreg.OpenKey(hive, key) as opened:
            count = winreg.QueryInfoKey(opened)[1]
            return {
                name: value
                for name, value, _ in (winreg.EnumValue(opened, n) for n in range(count))
            }
    except OSError:
        return {}


def _fits(path: Path) -> bool:
    kernel32 = ctypes.WinDLL("kernel32")
    mount, volume = ctypes.create_unicode_buffer(261), ctypes.create_unicode_buffer(64)
    if not kernel32.GetVolumePathNameW(c_wchar_p(str(path)), mount, len(mount)):
        return False
    if not kernel32.GetVolumeNameForVolumeMountPointW(mount, volume, len(volume)):
        return False
    # \\?\Volume{...}\ to {...}, which is what the settings are kept under.
    identifier = volume.value[volume.value.find("{") : volume.value.find("}") + 1]
    return has_room(
        path.stat().st_size,
        _values(winreg.HKEY_CURRENT_USER, f"{BIN_SETTINGS}\\{identifier}"),
        {
            **_values(winreg.HKEY_CURRENT_USER, POLICIES),
            **_values(winreg.HKEY_LOCAL_MACHINE, POLICIES),
        },
    )


def _method(name: str, *kinds: object) -> object:
    return COMMETHOD([], HRESULT, name, *((["in"], kind, f"a{n}") for n, kind in enumerate(kinds)))


class _ShellItem(comtypes.IUnknown):  # type: ignore[misc, no-any-unimported]  # an untyped base, as above
    _iid_ = GUID("{43826D1E-E718-42EE-BC55-A1E261C37BFE}")
    _methods_: ClassVar[list[object]] = []


_Item: Any = POINTER(_ShellItem)


class _ProgressSink(comtypes.IUnknown):  # type: ignore[misc, no-any-unimported]  # an untyped base, as above
    """`IFileOperationProgressSink`. The order is the interface."""

    _iid_ = GUID("{04B0F1A7-9490-44BC-96E1-4296A31252E2}")
    _methods_: ClassVar[list[object]] = [
        _method("StartOperations"),
        _method("FinishOperations", HRESULT),
        _method("PreRenameItem", DWORD, _Item, LPCWSTR),
        _method("PostRenameItem", DWORD, _Item, LPCWSTR, HRESULT, _Item),
        _method("PreMoveItem", DWORD, _Item, _Item, LPCWSTR),
        _method("PostMoveItem", DWORD, _Item, _Item, LPCWSTR, HRESULT, _Item),
        _method("PreCopyItem", DWORD, _Item, _Item, LPCWSTR),
        _method("PostCopyItem", DWORD, _Item, _Item, LPCWSTR, HRESULT, _Item),
        _method("PreDeleteItem", DWORD, _Item),
        _method("PostDeleteItem", DWORD, _Item, HRESULT, _Item),
        _method("PreNewItem", DWORD, _Item, LPCWSTR),
        _method("PostNewItem", DWORD, _Item, LPCWSTR, LPCWSTR, DWORD, HRESULT, _Item),
        _method("UpdateProgress", UINT, UINT),
        _method("ResetTimer"),
        _method("PauseTimer"),
        _method("ResumeTimer"),
    ]


class _FileOperation(comtypes.IUnknown):  # type: ignore[misc, no-any-unimported]  # an untyped base, as above
    """`IFileOperation`. The order is the interface, used or not."""

    _iid_ = GUID("{947AAB5F-0A5C-4C13-B4D6-4BF7836FC9F8}")
    _methods_: ClassVar[list[object]] = [
        COMMETHOD(
            [],
            HRESULT,
            "Advise",
            (["in"], POINTER(_ProgressSink), "sink"),
            (["out"], POINTER(DWORD), "cookie"),
        ),
        _method("Unadvise", DWORD),
        _method("SetOperationFlags", DWORD),
        _method("SetProgressMessage", LPCWSTR),
        _method("SetProgressDialog", c_void_p),
        _method("SetProperties", c_void_p),
        _method("SetOwnerWindow", HWND),
        _method("ApplyPropertiesToItem", _Item),
        _method("ApplyPropertiesToItems", c_void_p),
        _method("RenameItem", _Item, LPCWSTR, c_void_p),
        _method("RenameItems", c_void_p, LPCWSTR),
        _method("MoveItem", _Item, _Item, LPCWSTR, c_void_p),
        _method("MoveItems", c_void_p, _Item),
        _method("CopyItem", _Item, _Item, LPCWSTR, c_void_p),
        _method("CopyItems", c_void_p, _Item),
        _method("DeleteItem", _Item, c_void_p),
        _method("DeleteItems", c_void_p),
        _method("NewItem", _Item, DWORD, LPCWSTR, LPCWSTR, c_void_p),
        _method("PerformOperations"),
        COMMETHOD([], HRESULT, "GetAnyOperationsAborted", (["out"], POINTER(BOOL), "aborted")),
    ]


class _OnlyRecycle(comtypes.COMObject):  # type: ignore[misc, no-any-unimported]  # an untyped base, as above
    """Stops a delete that would not go to the Recycle Bin.

    The names are the interface's, and `this` has to be called `this`: comtypes
    reads the name to decide how to call the method. Windows takes an unanswered
    call for a refusal, so every one it makes during a delete is answered.
    """

    _com_interfaces_: ClassVar[list[object]] = [_ProgressSink]

    def __init__(self) -> None:
        super().__init__()
        self.recycled = False

    def PreDeleteItem(self, this: object, flags: int, _item: object) -> int:
        return OK if flags & WILL_BE_RECYCLED else ABORT

    def PostDeleteItem(
        self, this: object, _flags: int, _item: object, outcome: int, in_the_bin: object
    ) -> int:
        self.recycled = outcome >= 0 and bool(in_the_bin)
        return OK

    def StartOperations(self, this: object) -> int:
        return OK

    def FinishOperations(self, this: object, _outcome: int) -> int:
        return OK

    def UpdateProgress(self, this: object, _total: int, _done: int) -> int:
        return OK

    def ResetTimer(self, this: object) -> int:
        return OK

    def PauseTimer(self, this: object) -> int:
        return OK

    def ResumeTimer(self, this: object) -> int:
        return OK


def recycle(path: Path) -> None:
    """Send one file to the Recycle Bin. Blocking; COM must be initialised.

    Raises:
        NotRecycledError: It is not in the Recycle Bin, and is still where it was.
    """
    if not _fits(path):
        raise NotRecycledError("the Recycle Bin is off, or may be too small for it")
    item = _Item()
    shell32 = WinDLL("shell32")
    shell32.SHCreateItemFromParsingName.argtypes = [
        c_wchar_p,
        c_void_p,
        POINTER(GUID),
        c_void_p,
    ]
    if shell32.SHCreateItemFromParsingName(str(path), None, byref(_ShellItem._iid_), byref(item)):
        raise NotRecycledError("Windows could not find the file")

    # By attribute, so that the test suite's guard can stand in front of it.
    operation: Any = comtypes.CoCreateInstance(FILE_OPERATION, _FileOperation, comtypes.CLSCTX_ALL)
    sink = _OnlyRecycle()
    refusal = "Windows did not put it in the Recycle Bin"
    try:
        operation.SetOperationFlags(FLAGS)
        operation.Advise(sink)
        operation.DeleteItem(item, None)
        operation.PerformOperations()
    except comtypes.COMError as error:
        refusal = f"Windows refused, {error.hresult & 0xFFFFFFFF:#x}"
    recycled = sink.recycled
    # Let go of before the caller closes COM, and before anything is raised: an
    # exception keeps this frame, and releasing these afterwards is a crash.
    del operation, item, sink
    if not recycled:
        raise NotRecycledError(refusal)
