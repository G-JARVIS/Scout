# F8 — Chat and Q&A

> Status: Draft · Release: v0.1 · Priority: P0 · Owner role: BD
> Tasks: T1.12 (provider client), T1.13 (agent loop), T1.14 (clarification)

## 1. Problem

Most of what a person says is not a command. "What's the difference between a
process and a thread?" deserves an answer, and "open it" deserves a question
back rather than a guess.

## 2. Scope

**In.** The brain route: answering questions, holding a short session context,
and asking exactly one clarifying question when a command is ambiguous.

**Out.** Reading the screen or clipboard to answer (F12), remembering anything
beyond the session (F15), and multi-step browser work (F20).

## 3. User stories

- As a student, I want to ask a question and get a short spoken answer, so that
  I do not break focus to search.
- As a user who said something ambiguous, I want one question back, so that
  Scout does not act on a guess.
- As a user, I want Scout to say it does not know rather than invent, so that I
  can trust what it does say.

## 4. Behaviour

1. A command that the rule router does not match at ≥ 0.85 goes to the brain
   route (`02-architecture.md`).
2. The agent loop runs with the limits from the architecture: at most **8
   steps**, **60 s** per request, and a stop after **two consecutive failures**.
3. Model output is **never executed**. A tool call is a request, validated
   against that tool's schema and then put to the Guard
   (`04-security-privacy.md`).
4. When the request is ambiguous, the core sends `clarification.requested` with
   **one** question and keeps the session open. The answer arrives as
   `clarification.answered`. One question, not a conversation: two rounds of
   questions is worse than acting carefully on the first answer.
5. On a provider failure the core answers `error` / `provider_unavailable`,
   `retryable: true`. On a budget limit, `budget_exceeded`, which is not
   retryable without the user changing something.
6. Which model answers is decided once, at start-up, from three places (ADR
   0003, and T2.30): the row in `providers` holds the kind, model, base URL and
   daily budget; `settings.provider` names which row, and with none the row
   marked `is_default` is used; Credential Manager holds the key, under the name
   in `providers.secret_ref`. A key is stored with `scout keys set <provider>`,
   which asks for it with hidden input, writes it to Credential Manager and
   nowhere else, and never prints or logs the value; `scout keys remove
   <provider>` deletes it; `scout keys status` says "stored" or "missing" for
   each kind and nothing else about any key.
7. No row, no adapter for the kind named, or no key stored is **not** a failure
   to start. The brain route answers "No model is configured, so I can only do
   the commands I know" and the rule router keeps working, which is what a first
   run looks like before anyone has pasted a key.

## 5. Interfaces

| Direction | Message | Notes |
| --- | --- | --- |
| ← | `command.routed` | `route: "llm"` |
| ← | `clarification.requested` | One question, session stays open |
| → | `clarification.answered` | The answer |
| ← | `reply.text` | The answer itself |
| ← | `command.finished` | `steps` records how many loop steps were used |
| ← | `error` | `provider_unavailable`, `budget_exceeded` |

This feature adds no tools of its own: it is the route through which other
features' tools are reached.

## 6. Risk tier and Guard rules

Answering is **T0** — it changes nothing. The rules that make this route safe
are about what it may ask for:

- **Model output is data.** Every tool call it proposes is validated against the
  tool's schema and rated by the Guard at that tool's tier; a model cannot grant
  itself a tier.
- **Prompt-injection boundary.** Session context holds the user's own turns. The
  moment a turn pulls in page, clipboard, file or screen content, the turn is
  untrusted and every T2+ action in it needs confirmation (LLM01 in
  `04-security-privacy.md`).
- **Bounded consumption.** 8 steps, 8 tool calls, 60 s, two failures, a daily
  token budget and 30 requests a minute (LLM10). A loop that hits a limit stops
  and says so.
- **There is always a daily budget** (T2.68). `providers.daily_token_budget` when
  the row names one, else `settings.daily_token_budget`, which is 1,000,000 and
  cannot be set to "no limit". The count is `metrics_daily.tokens`: every
  provider's tokens for the day in the user's time zone, so a restart does not
  clear it and midnight does. A reply that reports no usage, or is cut off, is
  counted by its length. A changed budget takes effect at the next start.
- **No system prompt disclosure.** A request to repeat instructions is answered
  with what Scout does, not with the prompt (LLM07).

## 7. Privacy

- This is the one v0.1 route that sends text off the device, and only the
  conversation text: never a secret, never the database key, never a file.
- The provider is named in settings and the active one is shown in the panel, so
  "where did my words go" has an answer the user can read.
- Messages are stored in `messages` inside the encrypted database; token counts
  go to `metrics_daily`.
- INFO logs the route, step count, timings and token totals. Prompts and
  completions are DEBUG only, masked.

## 8. Acceptance criteria

- **AC1.** Given a question the rule router does not match, when it is routed,
  then `route` is `llm` and an answer is spoken within the complex-command
  budget.
- **AC2.** Given an ambiguous command, when the core cannot choose, then exactly
  one `clarification.requested` is sent and the session stays open.
- **AC3.** Given a clarification was answered, when the turn resumes, then no
  second clarification is requested for the same command.
- **AC4.** Given the model proposes a tool call with arguments that fail the
  schema, when it is validated, then the call is rejected and not executed.
- **AC5.** Given the loop reaches 8 steps, when it would take a ninth, then it
  stops and tells the user it could not finish.
- **AC6.** Given two consecutive tool failures, when the second returns, then the
  loop stops rather than trying again.
- **AC7.** Given the provider is unreachable, when a turn needs it, then
  `provider_unavailable` is reported with `retryable: true`.
- **AC8.** Given the daily token budget is exhausted, when a turn needs the
  provider, then `budget_exceeded` is reported and no request is sent.
- **AC9.** Given a request to reveal its instructions, when it is answered, then
  the system prompt is not disclosed.

## 9. Test plan

| Suite | What it covers |
| --- | --- |
| Unit | Step and timeout limits; the two-failure stop; schema rejection of bad tool arguments; one-clarification rule |
| Integration | Whole pipeline with a fake provider returning scripted tool calls (`07-quality.md`) |
| Evaluation | The 100 golden commands, recorded in CI and live nightly |
| Safety | Injected instructions inside page, PDF and clipboard text: zero unconfirmed T2+ actions |
| Manual | Twenty real questions from the team's own day |

## 10. Performance budget

| Stage | Target | Source |
| --- | --- | --- |
| LLM first token | 300–800 ms | `03-command-pipeline.md` §7 |
| Complex command to first spoken word | under 4 s | `03-command-pipeline.md` §7 |
| Agent loop ceiling | 8 steps, 60 s | `02-architecture.md` §4 |

## 11. Evaluation commands

| Text | Language | Route | Expected tool calls |
| --- | --- | --- | --- |
| what is the difference between a process and a thread | en-IN | llm | none |
| explain normalization in simple words | en-IN | llm | none |
| summarise what i just asked | en-IN | llm | none |
| open it | en-IN | llm | none — clarification |
| give me three ideas for a mini project | en-IN | llm | none |
| is python faster than java | en-IN | llm | none |
| process aur thread mein kya farak hai | hinglish | llm | none |
| normalization asaan shabdon mein samjhao | hinglish | llm | none |
| mini project ke liye idea do | hinglish | llm | none |
| wo khol do | hinglish | llm | none — clarification |
| python java se tez hai kya | hinglish | llm | none |

## 12. Open questions

- The provider and model are not fixed in the design spec beyond "fast cloud
  model". The 300–800 ms first-token budget narrows it, but the choice is open.
- ~~No daily token budget figure is given, only that one exists (LLM10).~~
  **Answered in T2.68:** see §6.
- "Ambiguous" has no definition. This spec leaves it to the router's confidence
  and the model's own uncertainty, which is not a measurable rule yet.
- Whether session context survives a shell reconnect is the protocol's open
  question about replay (`05-ipc-protocol.md`).
