# ADR 0006 — Our own agent loop, not a framework

- **Status:** Accepted
- **Date:** 2026-12-21
- **Source:** `docs/design/scout-design-spec.md` → Tech stack (Agent loop), End-to-end command workflow
- **Specs:** `docs/specs/03-command-pipeline.md`, `docs/specs/04-security-privacy.md`

## Context

The brain route needs a loop: send the request and the allowed tools to the
model, receive a tool call, run it, feed the result back, repeat until the task is
done or a limit is hit.

Frameworks exist for exactly this (LangGraph, LangChain, and others). The
question is whether Scout should use one.

What Scout's loop must do that a generic loop does not:

- Put the **Guard between the model's proposal and execution**, every time, with no
  path around it (ADR 0004).
- Enforce hard bounds: **8 steps, 60 s per request, stop after two failures, 10 s
  per tool** (OWASP LLM06, LLM10).
- Build a prompt from an exact, auditable set: system rules, active window title,
  current mode, **top 5** relevant memories, **last 6** turns, and only the tools
  allowed in this mode — no secrets, ever.
- Track which context came from **untrusted** sources, through the whole turn, so
  the untrusted-content rule can fire.
- Ask **one** clarifying question and keep the session open.
- Stream for first-token latency against a 4 s budget on an 8 GB laptop.
- Account tokens against a daily budget and fail over between providers.
- Be explainable in an interview and readable in a review — this is a portfolio
  project.

## Decision

Write the loop, using the providers' **native function calling** through the
adapter in ADR 0003. Roughly a few hundred lines in
`core/scout/brain/agent_loop.py`.

The loop owns: prompt assembly, the tool-call cycle, the Guard call before every
execution, step and time limits, the failure counter, untrusted-content
propagation, clarifying questions, cancellation, and the `actions` audit rows.

Framework dependencies stay out of this path. LangGraph remains the design spec's
named fallback if the loop proves inadequate.

## Consequences

**Good**

- **The Guard cannot be bypassed**, because there is no framework-internal path
  from a model response to an executed tool.
- Every limit is one readable number in one file, directly testable; the safety
  and evaluation suites assert against real behaviour.
- The prompt contains exactly what the spec says and nothing else — no hidden
  framework preamble that could leak context or waste tokens.
- Latency is ours to control: no abstraction layers between the socket and the
  first spoken word.
- One fewer large dependency in the most security-sensitive part of the system
  (OWASP LLM03).
- The whole control flow fits in one review and one explanation.

**Bad / costs**

- Everything a framework gives free is ours to build: retries, streaming,
  tool-result formatting, token accounting, partial-failure handling, and the
  per-provider differences in function-calling dialects.
- Bugs in the loop are our bugs, with no community fixing them.
- No free access to framework extras (tracing, graph visualisation, prebuilt
  patterns, swappable memory backends).
- Reimplementation risk if requirements grow towards branching or parallel tool
  calls — the loop is deliberately sequential.
- Multi-provider differences land in our code rather than in an upstream
  abstraction.

## Alternatives considered

| Alternative | Why not |
| --- | --- |
| LangGraph | Powerful, but its graph execution sits between the model and the tool — exactly where the Guard must be the only thing. Heavier dependency, more surface to audit, harder to explain. Retained as the design spec's fallback. |
| LangChain agents | Prompt and tool handling are largely implicit; hard to guarantee "the prompt contains only these six things" or to pin behaviour for recorded-response tests. |
| A provider's hosted agent or assistant API | Ties the project to one provider, conflicts with bring-your-own-key and offline mode, and moves orchestration off the device. |
| Model-driven planning with no step limit | Directly contradicts the excessive-agency mitigation. The 8-step bound is a security control. |
| Prompt-chaining with no loop at all | Cannot complete multi-step tasks such as workspace modes or browser tasks. |

## Notes

Related: ADR 0003 (the adapter this loop calls) and ADR 0004 (the Guard it calls
before every execution). If the loop is ever replaced, the Guard call and the
limits are the contract that must survive.
