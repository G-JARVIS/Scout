"""Shared fixtures, for every suite.

The credential store fixture is here rather than in one test module because
the config tests, the store tests and the pipeline's end-to-end test all need
it, and because no test should ever reach the real Windows Credential Manager:
a test suite that writes to the developer's own keyring is a test suite that
leaves things behind.

It moved up from `tests/unit/` in T1.34 for the second of those reasons. While
it sat in one suite, a test in another suite that opened the database reached
the real keyring -- which fails in CI and succeeds, invisibly, on a developer's
own machine. The rule the docstring already stated only holds from the root.

The machine guard is here for the same reason. `tests/machine.py` says what it
stops, and why it has to fail the test as well as refuse the call.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import keyring
import pytest
import structlog
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError

from tests.machine import MACHINE, MARKER, MachineGuard

_configure = structlog.configure


def _configure_for_tests(*args: Any, **options: Any) -> None:
    """`structlog.configure`, with loggers that never keep an old set-up.

    Scout's loggers keep the one they were first used with, which is right for one
    process and wrong for a thousand tests: a logger first used under an earlier
    test's set-up is not heard by `capture_logs`, and a test that says "this was
    not logged" then passes having heard nothing.
    """
    _configure(*args, **{**options, "cache_logger_on_first_use": False})


def pytest_configure() -> None:
    """Before collection, so that importing a test module is covered too."""
    MACHINE.install()
    structlog.configure = _configure_for_tests


def pytest_unconfigure() -> None:
    MACHINE.uninstall()


@pytest.fixture(autouse=True)
def logging_as_it_was() -> Iterator[None]:
    """Give the next test the logging this one was given.

    A script under test turns the level down to WARNING for the whole process, and
    every later test that listens for an INFO line then hears silence.
    """
    before = structlog.get_config()
    yield
    structlog.configure(**before)


@pytest.fixture(autouse=True)
def machine_guard(request: pytest.FixtureRequest) -> Iterator[MachineGuard]:
    """Fail any test that tried to act on this computer, unless it is marked."""
    with MACHINE.around(allowed=request.node.get_closest_marker(MARKER) is not None):
        yield MACHINE
    if attempts := MACHINE.taken():
        pytest.fail(f"this test tried to act on the computer: {', '.join(attempts)}")


class InMemoryKeyring(KeyringBackend):
    """A keyring that keeps nothing on the machine running the tests."""

    priority = 1

    def __init__(self) -> None:
        # keyring ships no type information for its backend base class.
        super().__init__()  # type: ignore[no-untyped-call]
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self.store.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.store[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        if (service, username) not in self.store:
            raise PasswordDeleteError(username)
        del self.store[(service, username)]


@pytest.fixture(autouse=True)
def credential_store(monkeypatch: pytest.MonkeyPatch) -> InMemoryKeyring:
    """Redirect every keyring call in the process to an in-memory store.

    For every test and not for those that ask: recording an action writes to the
    credential store too (ADR 0012), and a test that did it unawares would write
    over the developer's own.
    """
    backend = InMemoryKeyring()
    monkeypatch.setattr(keyring, "get_keyring", lambda: backend)
    monkeypatch.setattr(keyring, "get_password", backend.get_password)
    monkeypatch.setattr(keyring, "set_password", backend.set_password)
    monkeypatch.setattr(keyring, "delete_password", backend.delete_password)
    return backend
