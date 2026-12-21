# ADR 0004 — A Guard with risk tiers, not prompt-level safety

- **Status:** Accepted
- **Date:** 2026-12-21
- **Source:** `docs/design/scout-design-spec.md` → Security and privacy model, End-to-end command workflow
- **Specs:** `docs/specs/04-security-privacy.md`, `docs/specs/03-command-pipeline.md`

## Context

Scout acts on a real machine: it opens apps, types into windows, moves files,
shuts the computer down. The thing deciding what to do is a language model, and a
language model can be wrong, and can be *steered* by content it reads — a web
page, a PDF, the clipboard, a screenshot (OWASP LLM01, LLM05, LLM06).

Instructions in the system prompt are not a control. They can be ignored,
overridden by injected text, or simply mis-followed, and nothing about them is
testable.

What the product actually needs:

- Nothing risky or irreversible happens without **explicit confirmation**.
- **Every action is logged**, including the ones that were refused.
- The whole thing is **provable** — a release gate demands zero unconfirmed risky
  actions, so safety must be observable from the outside.
- Users must be able to trust it in week 1, before there is any track record.

## Decision

**The LLM proposes actions; a Guard decides.** Security lives in code, on the path
of every tool call, from the rule route as much as the brain route.

Each tool declares a **risk tier** in its manifest; the Guard enforces it:

| Tier | Meaning | Rule |
| --- | --- | --- |
| T0 | Read or informational | Runs |
| T1 | Local and reversible | Runs; logged with undo where possible |
| T2 | Sensitive or sends data out | Voice "yes" or a click |
| T3 | Destructive or hard to undo | Click or typed confirmation |
| T4 | Never allowed | Refused |

The Guard checks three things per call: the plugin's **permission scope**, the
tool's **risk tier**, and whether this turn touched **untrusted content**.

**The untrusted-content rule:** content from the screen, clipboard, web and files
is marked untrusted (`messages.is_untrusted`), and **any T2+ action in a turn that
involved untrusted content always needs confirmation** — even where it would
otherwise run.

Supporting invariants, all enforced in code:

- LLM output is **never executed**. No shell tool, no `eval`, no `exec`.
- **Every tool argument is validated against its schema**; reject, never coerce.
- Paths are restricted to granted folders; URLs must be `http(s)`; deletes go to
  the Recycle Bin only.
- The agent loop is bounded: 8 steps, 60 s, stop after two failures, 10 s per
  tool.
- Plugins cannot change Guard settings, and personality never overrides the Guard.
- Every decision is written to the append-only `actions` log with the
  confirmation kind and outcome.

## Consequences

**Good**

- Safety is **testable**: the safety suite feeds injected instructions through the
  real pipeline and asserts zero unconfirmed T2+ actions. A prompt rule could
  never be asserted this way.
- A wrong or hijacked model cannot cause a destructive action on its own — the
  worst case is a refused or confirmed action, recorded either way.
- Users get a visible, honest account of what happened (F17 action log and undo).
- Tool authors reason about one number instead of security in general.
- The blast radius of a bad plugin is its granted scopes, not the whole machine.

**Bad / costs**

- **Confirmation fatigue** is a real risk; too many prompts and users stop
  reading them. Tier assignments must be conservative but not reflexive, and the
  summary shown must be worth reading.
- Every tool needs a tier, and a wrong tier is a security bug — tier choices
  belong in review.
- T2+ work cannot complete while no UI is attached, which constrains any future
  headless mode.
- The Guard is on the hot path of every call, so it must stay fast and must never
  be bypassed "just for the rule route".
- A voice "yes" is weaker than a click when someone else is in the room; the
  design spec accepts this for v1 and defers voice verification (F24).
- More code than a prompt rule, and it must be unit-tested per tier.

## Alternatives considered

| Alternative | Why not |
| --- | --- |
| Safety rules in the system prompt | Not enforceable, not testable, and defeated by prompt injection — the exact threat. |
| Confirm everything | Unusable. "Volume 30" and "open Chrome" are 20-a-day commands; a prompt on each kills the product. |
| Confirm nothing, rely on undo | Shutdown, sending a message and closing unsaved apps cannot be undone. |
| A model-based safety classifier | Another model that can be fooled, plus latency, plus cost. The Guard's rules are deterministic and auditable. |
| OS-level sandboxing of the whole app | Scout's job is to control the user's desktop; sandboxing it away from the desktop defeats the product. Least privilege is applied per plugin instead. |
| Tiers decided by the LLM per call | Hands the decision back to the component being constrained. Tiers are static, in the manifest, reviewed by a human. |

## Notes

Related: ADR 0005 (plugin manifests declare the tier and the permissions the
Guard checks) and ADR 0006 (the loop bounds that stop excessive agency).
