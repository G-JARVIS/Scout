# Minimal stubs for onnxruntime, which ships no py.typed marker.
#
# Only what the voice detector uses. The runtime takes and returns numpy
# arrays, which is why the signatures are loose: ORT decides the output types
# from the model, and the caller is the one that knows them.

from collections.abc import Sequence
from typing import Any

class SessionOptions:
    inter_op_num_threads: int
    intra_op_num_threads: int
    def __init__(self) -> None: ...

class NodeArg:
    name: str
    type: str
    shape: list[int | str | None]

class InferenceSession:
    def __init__(
        self,
        path_or_bytes: str | bytes,
        sess_options: SessionOptions | None = ...,
        providers: Sequence[str] | None = ...,
    ) -> None: ...
    def run(
        self,
        output_names: Sequence[str] | None,
        input_feed: dict[str, Any],
    ) -> list[Any]: ...
    def get_inputs(self) -> list[NodeArg]: ...
    def get_outputs(self) -> list[NodeArg]: ...

def get_available_providers() -> list[str]: ...
