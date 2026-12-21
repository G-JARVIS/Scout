# ADR 0003 — Bring-your-own-key LLM provider adapter

- **Status:** Accepted
- **Date:** 2026-12-21
- **Source:** `docs/design/scout-design-spec.md` → Key decisions, Tech stack, Constraints and risks
- **Specs:** `docs/specs/02-architecture.md`, `docs/specs/04-security-privacy.md`, `docs/specs/06-data-model.md`

## Context

Scout needs a capable LLM with native function calling for the brain route. The
project has no revenue and no billing system, and cannot pay for inference on
behalf of 3 to 10 daily users — let alone meter it.

At the same time:

- Free tiers exist (Gemini Flash, Groq) but their limits **change without
  notice**, and a change must not break the product.
- Users have different preferences and different accounts; some will want Claude
  or OpenAI, some will want nothing to leave the machine at all.
- The privacy promise requires that the user **sees which provider receives their
  text** and can switch to offline mode.
- An agent loop can burn a free quota quickly (OWASP LLM10).

## Decision

**The user brings their own API key.** The core talks to the model through one
**provider adapter** interface with several implementations, selectable at
runtime:

| Kind | Role |
| --- | --- |
| `gemini`, `groq` | Default cloud options — free tiers, fast first token |
| `anthropic`, `openai_compat` | Optional, user's choice |
| `ollama` | Offline mode with a small local model |

- Providers are rows in the `providers` table: `kind`, `model`, `base_url`,
  `secret_ref`, `is_default`, `daily_token_budget`.
- **Keys are never stored in the database, config or prompts.** They live in
  Windows Credential Manager; the database holds only the credential entry's
  name.
- The adapter owns: request building, native function-calling translation,
  streaming for first-token latency, retries, timeouts, token accounting against
  `daily_token_budget`, and failover to a configured fallback provider.
- The active provider is visible in the UI, and offline mode is one setting away.
- Recorded provider responses drive the evaluation suite in CI, so tests need no
  key at all.

## Consequences

**Good**

- No inference cost and no billing system for the project, ever.
- A provider's free-tier change is a settings problem, not an outage: switch
  provider, or fail over automatically.
- Offline mode is a first-class provider, not a separate code path, so the
  privacy promise is implementable.
- Recorded responses make CI deterministic and key-free.
- Token budgets and rate limits land in one place, which is also where LLM10 is
  mitigated.

**Bad / costs**

- **Onboarding friction:** the user must obtain and paste a key. Mitigated with a
  direct link in the setup wizard and the offline option.
- The adapter must paper over genuinely different function-calling dialects, and
  each new provider is real work plus a new set of failure modes.
- Behaviour varies by model. The evaluation suite's 90% target is only meaningful
  per provider, so a provider switch needs a re-run.
- Quality and latency are outside the project's control; a provider can degrade
  overnight.
- Users on free tiers hit rate limits during heavy use, which surfaces as
  `provider_unavailable` or `budget_exceeded` errors rather than answers.
- Supporting Ollama means supporting much smaller models that may not follow tool
  schemas reliably — the Guard matters even more there.

## Alternatives considered

| Alternative | Why not |
| --- | --- |
| Project-paid shared key | Costs money, needs metering and abuse control, and puts the project in the data path for every user. |
| Single hard-coded provider | One free-tier change breaks the product for everyone; no offline story. |
| Local-only LLM for everyone | A small Ollama model on an 8 GB machine without a GPU cannot hit the 4 s first-word target or follow tool schemas reliably. Kept as opt-in offline mode. |
| An abstraction library (LiteLLM and similar) | Adds a dependency in the most security-sensitive path, obscures provider-specific function-calling behaviour, and is hard to pin for recorded-response testing. |
| Keys in `config.toml` | Plain text on disk, easy to leak to a repository or a log. Credential Manager is the only acceptable store. |

## Notes

Related: ADR 0006 (own agent loop) — the loop is what calls this adapter, and
keeping both in-house is what makes token budgets and failover enforceable.
