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
"""

from __future__ import annotations

import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError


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


@pytest.fixture
def credential_store(monkeypatch: pytest.MonkeyPatch) -> InMemoryKeyring:
    """Redirect every keyring call in the process to an in-memory store."""
    backend = InMemoryKeyring()
    monkeypatch.setattr(keyring, "get_keyring", lambda: backend)
    monkeypatch.setattr(keyring, "get_password", backend.get_password)
    monkeypatch.setattr(keyring, "set_password", backend.set_password)
    monkeypatch.setattr(keyring, "delete_password", backend.delete_password)
    return backend
