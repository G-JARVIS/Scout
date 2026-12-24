# Minimal stubs for sounddevice, which ships no py.typed marker.
#
# The raw input stream the capture path uses and the output stream spoken
# replies use. The callback signature is PortAudio's:
# (indata, frame_count, time_info, status). `indata` is a buffer of int16 for a
# RawInputStream, and the time info is a CFFI struct nothing here reads.

from collections.abc import Callable
from typing import Any

class CallbackFlags:
    def __bool__(self) -> bool: ...

class RawInputStream:
    def __init__(
        self,
        samplerate: float | None = ...,
        blocksize: int | None = ...,
        device: int | str | None = ...,
        channels: int | None = ...,
        dtype: str | None = ...,
        latency: float | str | None = ...,
        callback: Callable[[Any, int, Any, CallbackFlags], None] | None = ...,
        finished_callback: Callable[[], None] | None = ...,
    ) -> None: ...
    def start(self) -> None: ...
    def stop(self, ignore_errors: bool = ...) -> None: ...
    def close(self, ignore_errors: bool = ...) -> None: ...
    @property
    def active(self) -> bool: ...

class OutputStream:
    def __init__(
        self,
        samplerate: float | None = ...,
        blocksize: int | None = ...,
        device: int | str | None = ...,
        channels: int | None = ...,
        dtype: str | None = ...,
        latency: float | str | None = ...,
    ) -> None: ...
    def start(self) -> None: ...
    def stop(self, ignore_errors: bool = ...) -> None: ...
    def close(self, ignore_errors: bool = ...) -> None: ...
    def write(self, data: Any) -> None: ...
    @property
    def active(self) -> bool: ...

def query_devices(device: int | str | None = ..., kind: str | None = ...) -> Any: ...
def default() -> Any: ...

__version__: str
