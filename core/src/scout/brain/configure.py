"""Which model answers, built from the settings and the `providers` table (T2.30).

ADR 0003 puts the facts about a provider in three places, each for a reason:

- the **row** in `providers` holds the kind, the model, the base URL and the
  daily token budget;
- the **settings file** names which row to use (`F8-chat-and-qa.md` §7: "the
  provider is named in settings");
- **Credential Manager** holds the key, and the row holds only `secret_ref`,
  the name of its entry.

This module is the one place those three are put together, and the rule it
enforces is that a missing piece is never fatal. A machine with no row, no
adapter for the kind named, or no key stored gets `None` -- and the pipeline
answers "No model is configured, so I can only do the commands I know." A core
that refused to start because nobody had pasted a key yet would be a core the
shell reports as crashed, on the first run, before the user has been asked for
anything.

Nothing here reads a key. `secret_exists` answers whether one is stored and
lets the value go; the adapters read it at the moment of use and never hold it.
"""

from __future__ import annotations

import uuid
from functools import partial
from typing import Final, Literal

import httpx

from scout.brain.google import DEFAULT_MODEL as GEMINI_MODEL
from scout.brain.google import GeminiProvider
from scout.brain.ollama import OLLAMA_URL, OllamaProvider, is_this_laptop
from scout.brain.openai_compat import GROQ_BASE_URL, GROQ_MODEL, OpenAiCompatProvider
from scout.brain.provider import Budget, Provider
from scout.config.secrets import secret_exists, secret_ref_for
from scout.config.settings import Settings
from scout.log import get_logger
from scout.store.connection import Connection
from scout.store.models import Provider as ProviderRow
from scout.store.repositories import Store
from scout.when import today_in

__all__ = [
    "BASE_URLS",
    "KINDS",
    "MODELS",
    "SUPPORTED",
    "budget_in_force",
    "ensure_provider",
    "is_local",
    "provider_for",
    "provider_from",
    "use_ollama",
]

log = get_logger(__name__)

Kind = Literal["gemini", "groq", "openai_compat", "anthropic", "ollama"]
"""The kinds `providers.kind` allows, as both the table and the settings say."""

KINDS: Final[tuple[Kind, ...]] = ("gemini", "groq", "openai_compat", "anthropic", "ollama")
"""Every kind the `providers` table allows, in ADR 0003's order."""

SUPPORTED: Final = frozenset({"gemini", "groq", "openai_compat", "ollama"})
"""The kinds this build has an adapter for.

`anthropic` is in ADR 0003 and in the table's CHECK constraint; its adapter is a
later task. A row naming it is reported as unavailable, not rejected: the row is
the user's and will work when the adapter lands.
"""

MODELS: Final[dict[Kind, str]] = {"gemini": GEMINI_MODEL, "groq": GROQ_MODEL}
"""The model to use for a kind Scout can configure on its own.

`openai_compat` is deliberately absent: it is "any API that speaks OpenAI's
shape", so its model and base URL are the user's to give and guessing one would
send their words to whichever company Scout guessed.
"""

BASE_URLS: Final[dict[Kind, str]] = {"groq": GROQ_BASE_URL}
"""Where a kind lives, when there is one answer. `gemini` carries its own."""


def provider_for(
    connection: Connection,
    settings: Settings,
    *,
    client: httpx.AsyncClient | None = None,
) -> Provider | None:
    """The provider this installation should use, or None when there is none.

    Args:
        connection: The open database, for the `providers` table.
        settings: The settings file; `settings.provider` names a kind.
        client: An HTTP client to share, for tests and for connection reuse.

    Returns:
        A provider ready to stream, or None when no row, no adapter or no key
        makes one possible. Each of those is logged with what was missing.
    """
    row = _row_for(connection, settings)
    if row is None:
        return None
    if settings.offline and not is_this_laptop(row.base_url or OLLAMA_URL):
        # Only a row edited by hand gets here, and no model is better than one
        # that is told what the user was promised would stay.
        log.warning("brain.not_on_this_laptop", kind=row.kind)
        return None
    return provider_from(
        row,
        budget=Budget(
            limit=_limit(row, settings),
            ledger=Store(connection).metrics,
            today=partial(today_in, settings.timezone),
        ),
        client=client,
    )


def budget_in_force(connection: Connection, settings: Settings) -> int:
    """What a day may cost with the provider in use, for the dashboard (F23 §4.5)."""
    return _limit(_row_for(connection, settings), settings)


def _limit(row: ProviderRow | None, settings: Settings) -> int:
    # 0 in a row is one that was never filled in, not a way out of having a limit.
    return (None if row is None else row.daily_token_budget) or settings.daily_token_budget


def is_local(provider: Provider | None) -> bool:
    """Whether what the user says stays on this laptop with this provider."""
    return isinstance(provider, OllamaProvider) and provider.on_this_laptop


def use_ollama(connection: Connection, model: str) -> None:
    """Write down which model in Ollama to use. It does not become the default."""
    providers = Store(connection).providers
    row = providers.of_kind("ollama")
    if row is None:
        providers.add(
            ProviderRow(id=str(uuid.uuid4()), kind="ollama", model=model, base_url=OLLAMA_URL)
        )
    elif row.model != model:
        providers.update(row.id, model=model)


def provider_from(
    row: ProviderRow, *, budget: Budget | None = None, client: httpx.AsyncClient | None = None
) -> Provider | None:
    """Build the adapter one row describes, or None when it cannot be built.

    Args:
        row: The provider to build.
        budget: What it may cost. Without one, a budget that starts empty.
        client: An HTTP client to share.
    """
    if row.kind not in SUPPORTED:
        log.warning("brain.unsupported_provider", kind=row.kind, model=row.model)
        return None

    budget = budget or Budget()
    if row.kind == "ollama":
        log.info("brain.provider", kind=row.kind, model=row.model, budget=budget.limit)
        return OllamaProvider(
            model=row.model, base_url=row.base_url or OLLAMA_URL, budget=budget, client=client
        )

    ref = row.secret_ref or secret_ref_for("provider", row.kind)
    if not secret_exists(ref):
        # Not an error and not a crash: the first run of a new installation
        # looks exactly like this.
        log.warning("brain.no_key", kind=row.kind, ref=ref)
        return None

    provider = _adapter(row, ref=ref, budget=budget, client=client)
    if provider is None:
        return None

    log.info(
        "brain.provider",
        kind=row.kind,
        model=row.model,
        ref=ref,
        budget=budget.limit,
    )
    return provider


def _adapter(
    row: ProviderRow,
    *,
    ref: str,
    budget: Budget,
    client: httpx.AsyncClient | None,
) -> Provider | None:
    """The adapter for one kind, with the key read at the moment of use."""
    if row.kind == "gemini":
        return GeminiProvider(model=row.model, budget=budget, client=client, secret_ref=ref)

    base_url = row.base_url or BASE_URLS.get(row.kind)
    if base_url is None:
        # `openai_compat` with no URL: there is nowhere to send the request.
        log.warning("brain.no_base_url", kind=row.kind)
        return None
    if not (is_this_laptop(base_url) or base_url.startswith("https://")):
        # The key goes in a header of every request, and the words in its body.
        log.warning("brain.address_not_encrypted", kind=row.kind)
        return None

    return OpenAiCompatProvider(
        kind=row.kind,
        model=row.model,
        base_url=base_url,
        secret_ref=ref,
        budget=budget,
        client=client,
    )


def ensure_provider(connection: Connection, kind: str) -> ProviderRow | None:
    """Make sure a row exists for `kind`, and that something is the default.

    Called when a key is stored (`scout keys set`): a key with no row would be a
    key the core never looks for.

    Returns:
        The row, or None for a kind whose model and base URL Scout cannot
        choose on the user's behalf.
    """
    providers = Store(connection).providers
    existing = providers.of_kind(kind)

    if existing is not None:
        if providers.default() is None:
            providers.update(existing.id, is_default=True)
            return existing.model_copy(update={"is_default": True})
        return existing

    known = next((one for one in MODELS if one == kind), None)
    if known is None:
        return None

    return providers.add(
        ProviderRow(
            id=str(uuid.uuid4()),
            kind=known,
            model=MODELS[known],
            base_url=BASE_URLS.get(known),
            secret_ref=secret_ref_for("provider", known),
            # The first provider configured is the one that answers. A second
            # one is added without taking over, because a user who adds a
            # fallback has not asked to switch to it.
            is_default=providers.default() is None,
        )
    )


def _row_for(connection: Connection, settings: Settings) -> ProviderRow | None:
    """The row the settings name, the default row, or None."""
    providers = Store(connection).providers
    named = "ollama" if settings.offline else settings.provider

    if named is None:
        row = providers.default()
        if row is None:
            log.info("brain.no_provider", reason="no_default_row")
        return row

    row = providers.of_kind(named)
    if row is not None:
        return row

    if named not in MODELS:
        # A kind Scout cannot describe on its own, named in settings with no row
        # to describe it. Saying so is more use than inventing a base URL.
        log.warning("brain.no_provider", reason="no_row_for_kind", kind=named)
        return None

    # A settings file alone is enough for the two kinds Scout knows by heart,
    # so a user who edited `provider = "gemini"` and stored a key is not also
    # required to create a row by hand.
    log.info("brain.row_from_settings", kind=named)
    return ProviderRow(
        id=f"settings-{named}",
        kind=named,
        model=MODELS[named],
        base_url=BASE_URLS.get(named),
        secret_ref=secret_ref_for("provider", named),
        is_default=True,
    )
