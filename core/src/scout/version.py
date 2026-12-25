"""What version of the core this is (T2.1).

One place, because two would drift: `plugin.toml`'s `min_core_version` is
checked against this, `hello.ok` reports it to the shell, and a plugin refused
for needing a newer core than the one reporting itself is the kind of bug that
takes an afternoon.

The installed metadata is the truth -- that is what a user's machine actually
has -- and `__version__` is the fallback for a checkout that was never
installed, such as a test run straight from the tree.
"""

from __future__ import annotations

from typing import Final

__all__ = ["as_numbers", "core_version"]

PARTS: Final = 3


def core_version() -> str:
    """The running core's version, as `MAJOR.MINOR.PATCH`."""
    from importlib.metadata import PackageNotFoundError, version  # noqa: PLC0415 - import cost

    from scout import __version__  # noqa: PLC0415 - avoids a cycle at import time

    try:
        return version("scout-core")
    except PackageNotFoundError:  # pragma: no cover - installed in every real run
        return __version__


def as_numbers(value: str) -> tuple[int, int, int]:
    """`"0.2.0"` as `(0, 2, 0)`, for comparing.

    Anything after the patch number is dropped: `0.2.0.dev1` and `0.2.0-rc1`
    both compare as `0.2.0`, because a plugin that works on the release works
    on the candidate for it.

    Raises:
        ValueError: Not a version at all.
    """
    head = value.strip().split("-", 1)[0].split("+", 1)[0]
    numbers = head.split(".")
    if len(numbers) < PARTS or not all(part.isdigit() for part in numbers[:PARTS]):
        raise ValueError(f"{value!r} is not a MAJOR.MINOR.PATCH version")
    major, minor, patch = (int(part) for part in numbers[:PARTS])
    return major, minor, patch
