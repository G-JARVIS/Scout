"""Offline mode is a promise about where words go, so it is tested as one (F22 §6).

"No connection leaves the laptop" and "no silent change to a cloud provider". Every
test here has a cloud key stored and a cloud provider chosen: the switch is worth
nothing if it only holds when there was nowhere else to go.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path

import pytest

from scout.brain import Conversation, Message, ProviderError, Role, collect, is_local, provider_for
from scout.config import Settings, secret_ref_for, write_secret
from scout.plugins.manifest import read_manifest
from scout.store import Connection, Store, apply_migrations, open_database
from scout.store.models import Provider as ProviderRow
from scout.stt import FasterWhisper, TranscriptionError
from scout.stt.engine import transcriber_for
from tests.ollama_server import FakeOllama, fake_ollama, hosts_spoken_to

ROOT = Path(__file__).resolve().parents[2]
SECRET = "my bank is the one on the corner"
OFFLINE = Settings(offline=True, provider="gemini", stt_engine="groq")


@pytest.fixture
def ollama() -> Iterator[FakeOllama]:
    with fake_ollama() as server:
        yield server


@pytest.fixture
def connection(tmp_path: Path, credential_store: object) -> Connection:
    write_secret(secret_ref_for("provider", "gemini"), "AIza-not-a-real-key")
    write_secret(secret_ref_for("provider", "groq"), "gsk_" + "a" * 48)
    path = tmp_path / "scout.db"
    opened = open_database(path, "b" * 64)
    apply_migrations(opened, path)
    return opened


def a_row(connection: Connection, base_url: str | None) -> None:
    Store(connection).providers.add(
        ProviderRow(
            id="00000000-0000-4000-8000-000000000001",
            kind="ollama",
            model="qwen3:4b",
            base_url=base_url,
        )
    )


def words() -> Conversation:
    talk = Conversation()
    talk.add(Message(role=Role.USER, text=SECRET))
    return talk


async def test_words_reach_this_laptop_and_no_other(
    connection: Connection, ollama: FakeOllama, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A proxy for the whole computer would be handed everything.
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.example.com:8080")
    monkeypatch.setenv("ALL_PROXY", "http://proxy.example.com:8080")
    spoken = hosts_spoken_to(monkeypatch)
    a_row(connection, ollama.url)

    provider = provider_for(connection, OFFLINE)
    assert provider is not None
    await collect(provider.stream(words()))

    assert SECRET in str(ollama.asked)
    assert set(spoken) == {"127.0.0.1"}


@pytest.mark.parametrize(
    "address",
    ["http://192.168.1.5:11434", "https://ollama.com", "http://127.0.0.1.example.com:11434"],
)
def test_another_computer_is_refused_even_when_the_row_was_edited(
    connection: Connection, address: str
) -> None:
    a_row(connection, address)
    assert provider_for(connection, OFFLINE) is None, "no model is better than that one"


def test_no_local_model_never_means_a_cloud_one(connection: Connection) -> None:
    assert provider_for(connection, OFFLINE) is None


async def test_a_local_name_that_became_a_cloud_model_gets_nothing(
    connection: Connection, ollama: FakeOllama
) -> None:
    """Ollama passes some models on to its own servers, from the same address."""
    a_row(connection, ollama.url)
    provider = provider_for(connection, OFFLINE)
    assert provider is not None
    ollama.models = [{"name": "qwen3:4b", "remote_host": "https://ollama.com:443"}]

    with pytest.raises(ProviderError):
        await collect(provider.stream(words()))
    assert ollama.asked == []


def test_speech_is_transcribed_here(monkeypatch: pytest.MonkeyPatch) -> None:
    def cloud(*_: object, **__: object) -> None:
        raise AssertionError("speech was about to go to a cloud")

    monkeypatch.setattr("scout.stt.engine.GroqWhisper", cloud)
    assert OFFLINE.speech_stays_here
    # The model may not be installed here. That is an error and not another engine.
    with suppress(TranscriptionError):
        assert isinstance(transcriber_for(OFFLINE), FasterWhisper)


def test_a_remote_ollama_is_not_called_local(connection: Connection) -> None:
    a_row(connection, "http://192.168.1.5:11434")
    assert not is_local(provider_for(connection, Settings(provider="ollama")))


def test_no_tool_can_turn_it_off() -> None:
    """A page that could would be a page that could have the words sent away."""
    for folder in (ROOT / "plugins").iterdir():
        if (folder / "plugin.toml").is_file():
            for tool in read_manifest(folder).tools:
                assert not re.search(r"offline|setting|provider", tool.name), tool.name


def test_everything_that_can_open_a_connection_is_known() -> None:
    """A new module that speaks to the network has to be thought about here."""
    speaks = {
        path.relative_to(ROOT).as_posix()
        for folder in ("core/src", "plugins")
        for path in (ROOT / folder).rglob("*.py")
        if re.search(
            r"^\s*(import|from) (httpx|urllib\.request|requests|aiohttp)\b",
            path.read_text("utf-8"),
            re.M,
        )
        and "/tests/" not in path.as_posix()
    }
    assert speaks == KNOWN


KNOWN = {
    "core/src/scout/brain/configure.py",
    "core/src/scout/brain/google.py",
    "core/src/scout/brain/ollama.py",
    "core/src/scout/brain/openai_compat.py",
    "core/src/scout/brain/provider.py",
    "core/src/scout/stt/cloud.py",
    "core/src/scout/models.py",
}
"""The providers, cloud speech, and the download of models, which sends no words."""
