# 0012 — Where the audit log ends is kept elsewhere

> Status: Accepted · Date: 2026-12-26 · Deciders: VC, BD
> Tasks: T2.71 · Amends ADR 0009

## Context

ADR 0009 chains the `actions` rows. A chain shows that each row follows the one
before it, and leaves three things unsaid:

- **That the last row is the last one.** A log with its newest rows removed adds
  up.
- **That the first row is where Scout cut it.** Retention removes rows older than
  180 days, after which the first row follows one that is gone, and an untouched
  log was reported as altered.
- **Which row is "before".** A row followed the last one of its own command,
  while verification read the table in order, so two commands running at once
  were reported as altered too.

A check that raises alarms about honest logs is a check people learn to ignore.

## Decision

**A row follows the last row written, whichever command it belongs to.** `seq`
still numbers a row within its command.

**Scout keeps a head outside the database**: the number of rows, the last
`row_hash`, and the `row_hash` retention last cut at. It is one entry in Windows
Credential Manager, `Scout / audit/head`, rewritten after every action.

- A new row follows the head and not the table. A log somebody shortened keeps a
  gap where the rows were, and carrying on does not close it.
- Retention removes rows from the front of the log only, and tells the head
  before and after.
- The row and the head are two writes. A log one row ahead of its head, or an
  age-out that was begun, is what stopping between them looks like and is not
  reported.
- A head that goes missing is reported from then on. A `settings` row,
  `audit.headed`, tells that from a log older than this decision, which is taken
  as it is found. Rows it already holds, linked within their own command, are
  accepted.
- With Credential Manager out of reach the action is still recorded.

## Consequences

- `--verify-audit` notices a log that was shortened, emptied, or rewritten with
  digests that add up.
- Each action costs a read and a write of one credential.
- It is evidence and not proof. Somebody who can use the user's own Windows
  account can write to Credential Manager as well, and could change both. Scout
  runs as that user, so there is nowhere it can write that they cannot.
- "Delete everything" removes the head along with the rows.

## Alternatives considered

| Option | Why not |
| --- | --- |
| Keep the head in the database | It is changed by whoever changes the rows, and an older copy of the file brings its own head with it. |
| Sign the head with a key | The key would be in Credential Manager, beside the head it protects. |
| Never let audit rows age out | `06-data-model.md` §2 promises 180 days, and the log says what the user did. |
