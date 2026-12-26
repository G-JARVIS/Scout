# ADR 0010 — Ask before reaching out in an untrusted turn

- **Status:** Accepted
- **Date:** 2026-12-26
- **Extends:** ADR 0004 (the untrusted-content rule)
- **Specs:** `docs/specs/04-security-privacy.md`, `docs/specs/03-command-pipeline.md`, `docs/specs/features/F6-open-and-search.md`

## Context

ADR 0004 asks for confirmation of any **T2+** action in a turn that involved
untrusted content. The tier says how much an action can damage, and opening a web
page or an application damages nothing, so both are T0.

A tier does not say where an action's effect lands. An address or a search query
carries whatever is written into it to somebody else's server, and starting a
program hands the machine to it. In a turn where the user's own words are the only
input that is exactly what they asked for. In a turn that has read a page or the
clipboard, the words may be somebody else's. F6 §6 already said such a URL "becomes
a confirmed action"; nothing in the Guard's rule made it one.

## Decision

A tool may declare **`outside_effect = true`** in its manifest. In a turn that
involved untrusted content, a call to such a tool needs a **click or typed
confirmation, whatever its tier**. The panel shows the whole target.

- It is a flag beside the tier, not a new tier. In an ordinary turn nothing changes:
  "open YouTube" still runs without a question.
- "Untrusted" is the one definition the Guard already has, tool results included. A
  narrower one for this rule would be a second list to keep right.
- The flag only tightens. A plugin that leaves it out gets ADR 0004's rule.
- `open_url`, `web_search`, `youtube_search` and `open_app` declare it, and a safety
  test fails if a shipped tool with a browser or launch scope does not.

`confirmation.requested` could carry tier 2 or 3 only; it now carries 0 to 3.

## Consequences

**Good**

- What a turn read cannot leave in an address without the user seeing the address.
- The rule stays in the Guard and stays deterministic; the model is not asked to
  judge anything.

**Bad / costs**

- A request the brain answers in several steps asks once it reaches a second outside
  step, because the first step's result makes the turn untrusted. Commands the
  router handles are one step and are not affected.
- A confirmed action ends the brain's turn (ADR 0006's loop), so such a request
  stops at the first thing it had to ask about.
- A third-party plugin can leave the flag out. The approval screen is the control
  for what a plugin may do at all; this rule is about what a turn may do with a
  plugin that is honest.
- A workspace mode's steps are not covered: the user wrote them, not the turn.

## Alternatives considered

| Alternative | Why not |
| --- | --- |
| Raise the four tools to T2 | "Open Chrome" is a twenty-a-day command; ADR 0004 rejects a prompt on each |
| Refuse them outright, as `type_text` is | The user can judge an address by reading it, which they cannot do with who wrote a text |
| Allow a list of known sites | A search on a known site carries the same words, and the list would never be right |
| Derive the flag from the permission scope | A scope covers a plugin, and one plugin may hold tools of both kinds |
