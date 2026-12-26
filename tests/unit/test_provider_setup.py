"""The configured provider, built from the settings and the table (T2.30).

Every test here runs against the in-memory credential store from
`tests/conftest.py`, which is the point: the thing being checked is what
happens when a key is there and when it is not, and neither answer may come
from the developer's own Credential Manager.

AC1 of this task is the one that is easy to get wrong in the other direction:
**no key must not be a crash.** A core that refused to start before anyone had
pasted a key would be a core the shell reports as crashed on the first run.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
import structlog
from pydantic import ValidationError

from scout.brain.configure import (
    KINDS,
    MODELS,
    SUPPORTED,
    ensure_provider,
    provider_for,
    provider_from,
)
from scout.brain.google import GEMINI_SECRET_REF
from scout.brain.provider import Budget, BudgetExceededError, Usage
from scout.config import Settings, secret_ref_for, write_secret
from scout.store import Connection, Store, apply_migrations, open_database
from scout.store.models import MetricsDay
from scout.store.models import Provider as ProviderRow

KEY = "c" * 64


@pytest.fixture
def store(tmp_path: Path, credential_store: object) -> Connection:
    path = tmp_path / "data" / "scout.db"
    connection = open_database(path, KEY)
    apply_migrations(connection, path)
    return connection


def add_row(
    connection: Connection,
    *,
    kind: str = "gemini",
    model: str = "gemini-2.0-flash",
    base_url: str | None = None,
    secret_ref: str | None = None,
    is_default: bool = True,
    daily_token_budget: int | None = None,
) -> ProviderRow:
    return Store(connection).providers.add(
        ProviderRow(
            id=str(uuid.uuid4()),
            kind=kind,  # type: ignore[arg-type]  # a test may name any of KINDS
            model=model,
            base_url=base_url,
            secret_ref=secret_ref,
            is_default=is_default,
            daily_token_budget=daily_token_budget,
        )
    )


# No provider at all


def test_an_empty_table_configures_no_provider(store: Connection) -> None:
    """A first run: the pipeline answers "No model is configured" and the rule
    router keeps working."""
    assert provider_for(store, Settings()) is None


def test_a_row_with_no_stored_key_configures_no_provider(store: Connection) -> None:
    """AC: if no key is stored, the app runs and reports the model unavailable."""
    add_row(store)

    with structlog.testing.capture_logs() as entries:
        assert provider_for(store, Settings()) is None

    reasons = [entry["event"] for entry in entries]
    assert "brain.no_key" in reasons, "the reason is logged, so the user can be told"


def test_a_missing_key_is_never_mistaken_for_a_different_provider(store: Connection) -> None:
    """A key for one provider does not make another one usable."""
    write_secret(secret_ref_for("provider", "groq"), "gsk-not-the-gemini-key")
    add_row(store, kind="gemini")

    assert provider_for(store, Settings()) is None


# A provider that is configured


def test_the_default_row_with_a_key_builds_a_provider(store: Connection) -> None:
    write_secret(GEMINI_SECRET_REF, "AIza-test")
    add_row(store, kind="gemini", model="gemini-2.0-flash")

    provider = provider_for(store, Settings())

    assert provider is not None
    assert provider.name == "gemini/gemini-2.0-flash", "the active provider is visible"


def test_a_groq_row_builds_the_openai_shaped_adapter(store: Connection) -> None:
    write_secret(secret_ref_for("provider", "groq"), "gsk-test")
    add_row(store, kind="groq", model="llama-3.3-70b-versatile")

    provider = provider_for(store, Settings())

    assert provider is not None
    assert provider.name == "groq/llama-3.3-70b-versatile"


def test_the_row_names_the_credential_entry(store: Connection) -> None:
    """`providers.secret_ref` is a name, and the one the adapter reads. A user
    with two keys for one company keeps them apart that way."""
    write_secret("provider/work-gemini", "AIza-work")
    add_row(store, kind="gemini", secret_ref="provider/work-gemini")

    assert provider_for(store, Settings()) is not None, "the row's own reference was read"


def test_the_default_row_wins_over_the_others(store: Connection) -> None:
    write_secret(GEMINI_SECRET_REF, "AIza-test")
    write_secret(secret_ref_for("provider", "groq"), "gsk-test")
    add_row(store, kind="groq", model="llama-3.3-70b-versatile", is_default=False)
    add_row(store, kind="gemini", model="gemini-2.0-flash", is_default=True)

    provider = provider_for(store, Settings())

    assert provider is not None
    assert provider.name.startswith("gemini/")


# What the settings choose


def test_the_settings_name_which_row_answers(store: Connection) -> None:
    """`F8-chat-and-qa.md` §7: "the provider is named in settings"."""
    write_secret(GEMINI_SECRET_REF, "AIza-test")
    write_secret(secret_ref_for("provider", "groq"), "gsk-test")
    add_row(store, kind="gemini", is_default=True)
    add_row(store, kind="groq", model="llama-3.3-70b-versatile", is_default=False)

    provider = provider_for(store, Settings(provider="groq"))

    assert provider is not None
    assert provider.name.startswith("groq/"), "the setting overrode the default row"


def test_the_settings_alone_are_enough_for_a_known_kind(store: Connection) -> None:
    """A user who edited config.toml and stored a key is not also required to
    write a row by hand."""
    write_secret(GEMINI_SECRET_REF, "AIza-test")

    provider = provider_for(store, Settings(provider="gemini"))

    assert provider is not None
    assert provider.name == f"gemini/{MODELS['gemini']}"


def test_a_kind_with_no_adapter_is_reported_rather_than_crashing(store: Connection) -> None:
    """`anthropic` and `ollama` are in ADR 0003 and in the table's CHECK
    constraint; their adapters are later tasks."""
    write_secret(secret_ref_for("provider", "anthropic"), "sk-ant-test")
    add_row(store, kind="anthropic", model="claude-3-5-haiku")

    with structlog.testing.capture_logs() as entries:
        assert provider_for(store, Settings()) is None

    assert "brain.unsupported_provider" in [entry["event"] for entry in entries]


def test_an_openai_compatible_row_needs_a_base_url(store: Connection) -> None:
    """ "Any API that speaks OpenAI's shape" has no default home, and guessing
    one would send the user's words to whichever company Scout guessed."""
    write_secret(secret_ref_for("provider", "openai_compat"), "sk-test")
    row = add_row(store, kind="openai_compat", model="some-model", base_url=None)

    assert provider_from(row) is None

    with_url = row.model_copy(update={"base_url": "https://example.invalid/v1"})
    provider = provider_from(with_url)
    assert provider is not None
    assert provider.name == "openai_compat/some-model"


# Keeping the row and the key together


def test_ensure_provider_creates_the_row_and_makes_it_the_default(store: Connection) -> None:
    row = ensure_provider(store, "gemini")

    assert row is not None
    assert row.kind == "gemini"
    assert row.model == MODELS["gemini"]
    assert row.secret_ref == GEMINI_SECRET_REF, "the row names the entry, never the key"
    assert row.is_default is True
    assert Store(store).providers.count() == 1


def test_ensure_provider_is_idempotent(store: Connection) -> None:
    first = ensure_provider(store, "groq")
    second = ensure_provider(store, "groq")

    assert first is not None
    assert second is not None
    assert first.id == second.id
    assert Store(store).providers.count() == 1


def test_a_second_provider_does_not_take_over(store: Connection) -> None:
    """Adding a key for a fallback is not asking to switch to it."""
    ensure_provider(store, "gemini")
    second = ensure_provider(store, "groq")

    assert second is not None
    assert second.is_default is False
    default = Store(store).providers.default()
    assert default is not None
    assert default.kind == "gemini"


def test_a_row_with_no_default_becomes_the_default(store: Connection) -> None:
    """A table whose only row was never marked default would leave the core
    with no model while the user can see a provider configured."""
    add_row(store, kind="groq", model="llama-3.3-70b-versatile", is_default=False)

    row = ensure_provider(store, "groq")

    assert row is not None
    assert row.is_default is True
    assert Store(store).providers.count() == 1


def test_a_kind_scout_cannot_describe_gets_no_row(store: Connection) -> None:
    assert ensure_provider(store, "openai_compat") is None
    assert Store(store).providers.count() == 0


# The kinds themselves


def test_every_supported_kind_is_a_kind_the_table_allows() -> None:
    """The CHECK constraint in `0001_initial.sql` is the list; SUPPORTED is the
    subset with an adapter, and a typo in either would be a row that cannot be
    written or a kind nobody can build."""
    assert set(KINDS) >= SUPPORTED
    assert set(MODELS) <= SUPPORTED


def test_every_kind_with_a_default_model_can_be_configured(store: Connection) -> None:
    for kind in MODELS:
        assert ensure_provider(store, kind) is not None, kind


# What a day may cost (T2.68)


def test_the_budget_survives_a_restart_and_starts_again_tomorrow(store: Connection) -> None:
    today = ["2026-12-26"]

    def after_a_restart() -> Budget:
        return Budget(limit=100, ledger=Store(store).metrics, today=lambda: today[0])

    after_a_restart().record(Usage(prompt_tokens=60, reply_tokens=40))

    with pytest.raises(BudgetExceededError):
        after_a_restart().check()

    today[0] = "2026-12-27"
    after_a_restart().check()


def test_counting_tokens_leaves_the_days_other_counters_alone(store: Connection) -> None:
    metrics = Store(store).metrics
    metrics.add(MetricsDay(day="2026-12-26", commands=7, ok=6))

    metrics.add_tokens("2026-12-26", 10)
    metrics.add_tokens("2026-12-26", 5)

    assert metrics.get("2026-12-26") == MetricsDay(day="2026-12-26", commands=7, ok=6, tokens=15)


@pytest.mark.parametrize(
    ("row", "settings", "expected"),
    [
        (None, Settings(), Settings().daily_token_budget),
        (0, Settings(), Settings().daily_token_budget),
        (None, Settings(daily_token_budget=5_000), 5_000),
        (2_000, Settings(daily_token_budget=5_000), 2_000),
    ],
)
def test_every_provider_has_a_daily_budget(
    store: Connection, row: int | None, settings: Settings, expected: int
) -> None:
    write_secret(GEMINI_SECRET_REF, "AIza-test")
    add_row(store, daily_token_budget=row)

    with structlog.testing.capture_logs() as entries:
        assert provider_for(store, settings) is not None

    assert [e["budget"] for e in entries if e["event"] == "brain.provider"] == [expected]


def test_the_budget_setting_cannot_be_no_limit() -> None:
    with pytest.raises(ValidationError):
        Settings(daily_token_budget=0)
