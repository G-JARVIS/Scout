"""Settings the libraries Scout loads take from the environment, and nowhere else.

They are read once, as the library starts. So each is set for that moment and
taken away again: every program Scout opens is given a copy of the environment,
and a limit meant for Scout is no business of the user's own notebook.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager

__all__ = ["set_for", "start_numpy"]


@contextmanager
def set_for(name: str, value: str) -> Iterator[None]:
    """Set a variable while a library starts, unless the user has set it."""
    if name in os.environ:
        yield
        return
    os.environ[name] = value
    try:
        yield
    finally:
        del os.environ[name]


def start_numpy() -> None:
    """Load numpy with one thread for linear algebra, which Scout never does.

    It sets aside about 30 MB for each thread, one for every processor: 490 MB
    on a 16-thread laptop, before anything has been said.
    """
    with set_for("OPENBLAS_NUM_THREADS", "1"):
        import numpy  # noqa: F401, PLC0415 - the import is the point
