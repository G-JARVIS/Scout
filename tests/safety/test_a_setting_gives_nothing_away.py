"""The settings screen shows whether there is a key, and nothing of it (F18 §6, §7)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
import structlog.testing

from scout.brain.configure import KINDS
from scout.config import ConfigError, Settings, secret_ref_for, write_secret
from scout.preferences import APPLIES, listed, providers
from scout.setup import apply_setting
from scout.store import Connection, apply_migrations, open_database

TYPED = "s3cret-that-was-typed"


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Iterator[Connection]:
    path = tmp_path / "data" / "scout.db"
    opened = open_database(path, "7" * 64)
    apply_migrations(opened, path)
    yield opened
    opened.close()


def test_a_key_is_in_nothing_the_shell_is_sent(connection: Connection) -> None:
    for kind in KINDS:
        write_secret(secret_ref_for("provider", kind), f"{TYPED}-{kind}")

    sent = [*listed(connection, Settings()), *providers(connection)]

    assert all(one.has_key for one in providers(connection))
    assert TYPED not in " ".join(row.model_dump_json() for row in sent)


@pytest.mark.parametrize("key", [*APPLIES, "profile.language", "provider.openai_compat"])
def test_what_is_typed_is_in_no_refusal_and_no_log(
    connection: Connection, tmp_path: Path, key: str
) -> None:
    """A key pasted into the wrong field is the likeliest way for one to leak."""
    said = ""
    with structlog.testing.capture_logs() as logged:
        try:
            apply_setting(connection, Settings(), key, TYPED, config_file=tmp_path / "config.toml")
        except ConfigError as refused:
            said = str(refused)
    assert TYPED not in said
    assert TYPED not in repr(logged)
