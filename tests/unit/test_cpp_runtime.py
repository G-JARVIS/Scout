"""The C++ runtime a built core carries (T3.39).

PyInstaller takes `msvcp140.dll` from the first folder on `PATH` that has one. A
Java folder there held 14.29, and the built core stopped with an access violation
once the speech engine loaded.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from cpp_runtime import current_runtime

ROOT = Path(__file__).resolve().parent.parent.parent
JAVA = r"C:\Program Files\Java\bin"


def current(tmp_path: Path, *names: str) -> Path:
    for name in names:
        (tmp_path / name).write_bytes(b"current")
    return tmp_path


def test_the_runtime_is_windows_own_whatever_was_on_path(tmp_path: Path) -> None:
    system = current(tmp_path, "msvcp140.dll", "vcruntime140_1.dll")
    found = [
        ("MSVCP140.dll", JAVA + r"\msvcp140.dll", "BINARY"),
        ("vcruntime140_1.dll", JAVA + r"\vcruntime140_1.dll", "BINARY"),
    ]

    packed = current_runtime(found, system)

    assert packed == [
        ("MSVCP140.dll", str(system / "MSVCP140.dll"), "BINARY"),
        ("vcruntime140_1.dll", str(system / "vcruntime140_1.dll"), "BINARY"),
    ]


def test_everything_else_is_left_as_it_was(tmp_path: Path) -> None:
    """A package's own renamed copy is the one it was built against."""
    found = [
        (r"numpy.libs\msvcp140-a4c2.dll", r"C:\venv\numpy.libs\msvcp140-a4c2.dll", "BINARY"),
        (r"ctranslate2\ctranslate2.dll", r"C:\venv\ctranslate2\ctranslate2.dll", "BINARY"),
    ]

    assert current_runtime(found, tmp_path) == found


def test_a_machine_without_the_runtime_does_not_build(tmp_path: Path) -> None:
    found = [("msvcp140.dll", JAVA + r"\msvcp140.dll", "BINARY")]

    with pytest.raises(FileNotFoundError, match="msvcp140"):
        current_runtime(found, tmp_path)


def test_the_spec_uses_it_on_what_it_collects() -> None:
    spec = (ROOT / "packaging" / "scout-core.spec").read_text(encoding="utf-8")
    assert "analysis.binaries = current_runtime(analysis.binaries)" in spec
