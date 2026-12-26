# ADR 0011 — A turn that read something may propose a memory, not save one

- **Status:** Accepted
- **Date:** 2026-12-26
- **Extends:** ADR 0004 (the untrusted-content rule)
- **Specs:** `docs/specs/features/F15-memory.md`, `docs/specs/04-security-privacy.md`, `docs/specs/03-command-pipeline.md`, `docs/specs/05-ipc-protocol.md`

## Context

`remember` is T0: saving a line the user asked for harms nothing. F15 §4.2 allows
two ways in, the user's own "remember ..." and a proposal they approve, and §6 says
a line that came from content Scout read needs approval whatever its tier. The Guard
had no rule for the second half. ADR 0004's rule starts at T2, so a T0 save ran in
any turn.

A memory is also not an ordinary write. It comes back in the prompt of later turns,
which read nothing and are therefore trusted. And it came back inside the system
message, next to Scout's own rules.

## Decision

1. **`memory.remember` is refused in a turn that involved untrusted content**, with
   the manifest flag `forget` and `type_text` already use.
2. **The refused line becomes a proposal.** The Guard marks a verdict that was refused
   *only* for what the turn had read. The agent loop hands such a call to the
   pipeline, which sends `memory.proposed` with the exact line and where the turn had
   read from. Nothing is saved until the user approves it. At most one proposal a
   turn (F15 §12).
3. **Memories are sent to the model in a message of their own**, after the system
   message, labelled as statements and not instructions, one line each.

Retrieved memories do **not** make a turn untrusted. Every saved line is now either
the user's own words or one they approved, and the few nearest memories go into every
brain turn: marking them would put a confirmation in front of nearly every action,
which is the prompt people learn to click through.

## Consequences

**Good**

- What Scout read cannot follow the user into later turns without their approval.
- The user is not told to say it again: the line is on screen, one click away.
- The rule is in the Guard; the prompt's wording is a second layer, not the control.

**Bad / costs**

- "Open Chrome and remember that I like it" may ask: once a tool has answered, the
  turn counts as untrusted. The rule route, which is what "remember ..." normally
  takes, is one step and is unaffected.
- Approval rests on the user reading the line. It is shown whole, with its source.
- Lines saved before this change were not checked. The panel lists them all.

## Alternatives considered

| Alternative | Why not |
| --- | --- |
| Raise `remember` to T2 | A question on every save the user asked for in those words |
| Ask with the confirmation panel | A confirmation ends the turn (ADR 0006), and the proposal card already asks exactly this |
| Refuse and offer nothing | F15 §6 wants approval, not a dead end |
| Treat every retrieved memory as untrusted | Nearly every brain turn would need a click |
