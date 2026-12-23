# Minimal stubs for comtypes.client. See comtypes/__init__.pyi.

from typing import Any

def CoGetObject(path: str, interface: Any = ..., dynamic: bool = ...) -> Any: ...
def CreateObject(
    progid: str,
    clsctx: int | None = ...,
    machine: str | None = ...,
    interface: Any = ...,
    dynamic: bool = ...,
) -> Any: ...
