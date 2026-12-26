"""`scout keys set` and `scout keys remove` (T2.30).

The command exists so that a provider key can be stored without a settings
screen, and the rules it has to keep are the ones in
`04-security-privacy.md` §2: the value is asked for with hidden input, it goes
to Windows Credential Manager and nowhere else, and it is never printed and
never logged.

Those are negatives, so they are tested as negatives: the key used here is a
distinctive string, and the tests assert it appears in the credential store and
in neither the terminal output nor any log entry. `builtins.input` is replaced
with something that fails, which is how "the input is hidden" is checked rather
than assumed -- a future edit that reads the key with `input()` would echo it on
the user's screen and in their shell history, and that edit fails here.
"""

from __future__ import annotations

import getpass
import io
from pathlib import Path

import pytest
import structlog

from scout.brain.configure import KINDS, provider_for
from scout.config import Settings, read_secret, secret_ref_for
from scout.config.secrets import SecretNotFoundError
from scout.main import main
from scout.store import Store, open_store

#: Not a real key, and distinctive enough to find anywhere it should not be.
TYPED_KEY = "AIza-do-not-print-me-0123456789"
GEMINI_REF = secret_ref_for("provider", "gemini")


@pytest.fixture(autouse=True)
def _temporary_profile(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The command creates Scout's folders and opens the store; keep both out
    of the real profile."""
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))


@pytest.fixture(autouse=True)
def _no_visible_input(monkeypatch: pytest.MonkeyPatch) -> None:
    """A key read with `input()` would be echoed; make that a failure."""

    def refuse(prompt: str = "") -> str:
        raise AssertionError("a key must be read with getpass, never with input")

    monkeypatch.setattr("builtins.input", refuse)


@pytest.fixture
def typed(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Answer the hidden prompt, and record that it was asked."""
    prompts: list[str] = []

    def ask(prompt: str = "") -> str:
        prompts.append(prompt)
        return TYPED_KEY

    monkeypatch.setattr(getpass, "getpass", ask)
    return prompts


# Storing a key


async def test_set_stores_the_key_in_the_credential_store(
    typed: list[str], credential_store: object, capsys: pytest.CaptureFixture[str]
) -> None:
    assert await main(["keys", "set", "gemini"]) == 0

    assert read_secret(GEMINI_REF) == TYPED_KEY
    assert typed, "the key was asked for with hidden input"
    assert "gemini" in typed[0].lower()
    assert GEMINI_REF in capsys.readouterr().out, "the user is told where it went"


async def test_the_key_is_never_printed(
    typed: list[str], credential_store: object, capsys: pytest.CaptureFixture[str]
) -> None:
    await main(["keys", "set", "gemini"])

    assert TYPED_KEY not in capsys.readouterr().out


async def test_the_key_is_never_logged(typed: list[str], credential_store: object) -> None:
    with structlog.testing.capture_logs() as entries:
        await main(["keys", "set", "gemini"])

    for entry in entries:
        assert TYPED_KEY not in repr(entry), entry["event"]


async def test_set_leaves_a_provider_row_pointing_at_the_entry(
    typed: list[str], credential_store: object
) -> None:
    """A key with no row is a key the core never looks for."""
    await main(["keys", "set", "gemini"])

    with open_store() as connection:
        rows = Store(connection).providers.all()

    assert len(rows) == 1
    assert rows[0].kind == "gemini"
    assert rows[0].secret_ref == GEMINI_REF, "the row names the entry, never the key"
    assert rows[0].is_default is True


async def test_the_stored_key_makes_a_provider(typed: list[str], credential_store: object) -> None:
    """The whole point of the command: afterwards there is a model."""
    await main(["keys", "set", "gemini"])

    with open_store() as connection:
        provider = provider_for(connection, Settings())

    assert provider is not None
    assert provider.name.startswith("gemini/")


async def test_setting_a_key_twice_replaces_it(
    monkeypatch: pytest.MonkeyPatch, credential_store: object
) -> None:
    keys = iter(["first-key", "second-key"])

    def ask(prompt: str = "") -> str:
        return next(keys)

    monkeypatch.setattr(getpass, "getpass", ask)

    assert await main(["keys", "set", "gemini"]) == 0
    assert await main(["keys", "set", "gemini"]) == 0

    assert read_secret(GEMINI_REF) == "second-key"
    with open_store() as connection:
        assert Store(connection).providers.count() == 1, "one row, not one per key"


async def test_a_second_provider_gets_its_own_entry(
    typed: list[str], credential_store: object
) -> None:
    await main(["keys", "set", "gemini"])
    await main(["keys", "set", "groq"])

    assert read_secret(secret_ref_for("provider", "groq")) == TYPED_KEY
    with open_store() as connection:
        default = Store(connection).providers.default()
    assert default is not None
    assert default.kind == "gemini", "adding a fallback is not asking to switch to it"


# Refusals


async def test_an_empty_entry_stores_nothing(
    monkeypatch: pytest.MonkeyPatch, credential_store: object, capsys: pytest.CaptureFixture[str]
) -> None:
    """Someone who pressed Enter by mistake has not stored an empty key: an
    empty secret turns "no key" into "a key that fails" later."""

    def ask_blank(prompt: str = "") -> str:
        return "   "

    monkeypatch.setattr(getpass, "getpass", ask_blank)

    assert await main(["keys", "set", "gemini"]) == 1

    with pytest.raises(SecretNotFoundError):
        read_secret(GEMINI_REF)
    assert "nothing was stored" in capsys.readouterr().out.lower()


async def test_an_unknown_provider_is_refused_with_the_list(
    typed: list[str], credential_store: object, capsys: pytest.CaptureFixture[str]
) -> None:
    assert await main(["keys", "set", "geminii"]) == 2

    output = capsys.readouterr().out
    for kind in KINDS:
        assert kind in output, "the message names what to type instead"
    assert not typed, "nothing was asked for, so nothing could be stored"


# Removing a key


async def test_remove_deletes_the_key(typed: list[str], credential_store: object) -> None:
    await main(["keys", "set", "gemini"])

    assert await main(["keys", "remove", "gemini"]) == 0

    with pytest.raises(SecretNotFoundError):
        read_secret(GEMINI_REF)


async def test_remove_says_what_it_means_for_the_model(
    typed: list[str], credential_store: object, capsys: pytest.CaptureFixture[str]
) -> None:
    await main(["keys", "set", "gemini"])
    capsys.readouterr()

    await main(["keys", "remove", "gemini"])

    assert "unavailable" in capsys.readouterr().out.lower()


async def test_removing_a_key_that_is_not_there_is_not_a_failure(
    credential_store: object,
) -> None:
    """Removing a provider should not fail because its key was already gone."""
    assert await main(["keys", "remove", "groq"]) == 0


async def test_the_app_runs_with_no_key_after_a_remove(
    typed: list[str], credential_store: object
) -> None:
    """AC: with no key stored the app still starts and reports the model as
    unavailable, rather than refusing to come up."""
    await main(["keys", "set", "gemini"])
    await main(["keys", "remove", "gemini"])

    with open_store() as connection:
        assert provider_for(connection, Settings()) is None

    assert await main(["--health"]) == 0


# What is stored, without saying what it is (T2.33)


async def test_status_reports_stored_and_missing(
    typed: list[str], credential_store: object, capsys: pytest.CaptureFixture[str]
) -> None:
    await main(["keys", "set", "gemini"])
    capsys.readouterr()

    assert await main(["keys", "status"]) == 0

    lines = dict(
        line.split() for line in capsys.readouterr().out.splitlines() if len(line.split()) == 2
    )
    assert lines["gemini"] == "stored"
    assert lines["groq"] == "missing"
    assert set(lines) == set(KINDS), "every kind is accounted for, not only the stored ones"


async def test_status_never_prints_the_key(
    typed: list[str], credential_store: object, capsys: pytest.CaptureFixture[str]
) -> None:
    """The one thing this command must not do, and the reason it exists."""
    await main(["keys", "set", "gemini"])
    capsys.readouterr()

    await main(["keys", "status"])

    output = capsys.readouterr().out
    assert TYPED_KEY not in output
    for fragment in (TYPED_KEY[:6], TYPED_KEY[-6:]):
        assert fragment not in output, "not a prefix, not a suffix, not a fingerprint"


async def test_status_never_logs_the_key(typed: list[str], credential_store: object) -> None:
    await main(["keys", "set", "gemini"])

    with structlog.testing.capture_logs() as entries:
        await main(["keys", "status"])

    for entry in entries:
        assert TYPED_KEY not in repr(entry), entry["event"]


async def test_status_with_nothing_stored_is_not_a_failure(
    credential_store: object, capsys: pytest.CaptureFixture[str]
) -> None:
    """A fresh installation has no keys, and asking about them is not an error."""
    assert await main(["keys", "status"]) == 0

    assert "stored" not in capsys.readouterr().out


async def test_status_takes_no_provider(credential_store: object) -> None:
    """It reports every kind, so naming one would be a second way to ask."""
    with pytest.raises(SystemExit) as refused:
        await main(["keys", "status", "gemini"])

    assert refused.value.code == 2


# Reading the key from standard input (T2.41)


async def test_stdin_stores_the_key_the_shell_piped_in(
    monkeypatch: pytest.MonkeyPatch, credential_store: object
) -> None:
    """How onboarding stores a key.

    The shell runs the core as a child process and writes the key to its
    standard input: a secret may not go over IPC (`05-ipc-protocol.md` §8), and
    a command-line argument is readable by every other process on the machine.
    """
    monkeypatch.setattr("sys.stdin", io.StringIO(f"{TYPED_KEY}\n"))

    assert await main(["keys", "set", "gemini", "--stdin"]) == 0

    assert read_secret(GEMINI_REF) == TYPED_KEY


async def test_stdin_does_not_ask_for_anything(
    monkeypatch: pytest.MonkeyPatch, credential_store: object
) -> None:
    """There is nobody at a terminal to ask.

    `getpass` on Windows reads the console directly, so a wizard that spawned
    this without `--stdin` would hang or fail rather than read the pipe.
    """

    def refuse(prompt: str = "") -> str:
        raise AssertionError("--stdin must not reach getpass")

    monkeypatch.setattr(getpass, "getpass", refuse)
    monkeypatch.setattr("sys.stdin", io.StringIO(f"{TYPED_KEY}\n"))

    assert await main(["keys", "set", "gemini", "--stdin"]) == 0


async def test_only_the_first_line_is_the_key(
    monkeypatch: pytest.MonkeyPatch, credential_store: object
) -> None:
    """A key is one line. Whatever follows is not part of the secret."""
    monkeypatch.setattr("sys.stdin", io.StringIO(f"{TYPED_KEY}\nand something else\n"))

    await main(["keys", "set", "gemini", "--stdin"])

    assert read_secret(GEMINI_REF) == TYPED_KEY


async def test_an_empty_pipe_stores_nothing(
    monkeypatch: pytest.MonkeyPatch, credential_store: object
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(""))

    assert await main(["keys", "set", "gemini", "--stdin"]) == 1

    with pytest.raises(SecretNotFoundError):
        read_secret(GEMINI_REF)


async def test_the_piped_key_is_never_printed(
    monkeypatch: pytest.MonkeyPatch, credential_store: object, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(f"{TYPED_KEY}\n"))

    await main(["keys", "set", "gemini", "--stdin"])

    output = capsys.readouterr().out
    assert TYPED_KEY not in output
    for fragment in (TYPED_KEY[:6], TYPED_KEY[-6:]):
        assert fragment not in output


async def test_the_piped_key_is_never_logged(
    monkeypatch: pytest.MonkeyPatch, credential_store: object
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(f"{TYPED_KEY}\n"))

    with structlog.testing.capture_logs() as entries:
        await main(["keys", "set", "gemini", "--stdin"])

    for entry in entries:
        assert TYPED_KEY not in repr(entry), entry["event"]


async def test_no_standard_input_at_all_is_reported_not_a_crash(
    monkeypatch: pytest.MonkeyPatch, credential_store: object
) -> None:
    """The packaged core is a windowed build (T2.24).

    Started without a pipe it has no standard input, and `sys.stdin` is None
    rather than empty. The wizard shows the exit code, so this has to be a
    failure it can explain and not an AttributeError.
    """
    monkeypatch.setattr("sys.stdin", None)

    assert await main(["keys", "set", "gemini", "--stdin"]) == 1

    with pytest.raises(SecretNotFoundError):
        read_secret(GEMINI_REF)


async def test_remove_takes_no_stdin_flag(credential_store: object) -> None:
    """Only `set` reads a key, so only `set` has the flag."""
    with pytest.raises(SystemExit) as refused:
        await main(["keys", "remove", "gemini", "--stdin"])

    assert refused.value.code == 2
