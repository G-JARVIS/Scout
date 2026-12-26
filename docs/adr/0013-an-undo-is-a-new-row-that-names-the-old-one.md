# 0013 — An undo is a new row that names the old one

> Status: Accepted · Date: 2026-12-26 · Deciders: VC, BD
> Tasks: T3.2, T3.3 · Amends ADR 0009

## Context

Three documents said three things about an undo. `05-ipc-protocol.md` answers
`action.undo` with `status: "undone"`. ADR 0009 speaks of a row's status moving
to `undone`. `06-data-model.md` §6 says a row is never updated, because
`row_hash` covers `status`, and that the undoing call is appended.

Appending is the only one that leaves the chain whole. It is missing one thing:
nothing says *which* action the new row took back, so nothing could tell the
user that an action has been undone, or stop it being undone twice.

## Decision

**An undo is an ordinary tool call, recorded as a new row. The row it undoes is
never changed.**

- A column, `actions.undoes`, holds the id of the action the row takes back. It
  is null on every other row.
- **It is hashed when it is set and left out of the digest when it is not.** A row
  written before the column existed has the digest it always had, and the link
  cannot be added, changed or removed without the row failing to verify.
- An action counts as undone when a row that names it is `ok`. An undo that was
  refused or failed took nothing back, and can be tried again.
- `undone` stays a word in the protocol, for the shell. It is never stored,
  although the column's CHECK allows it.
- An undo is not itself undone. That would be redo, which F17 leaves out.

**A call that was stopped is recorded too.** A tool cut off by the user or by its
time limit left no row, although it may have done its work by then. It is now a
`failed` row with the error `stopped`.

## Consequences

- `--verify-audit` and the panel's Verify button cover undos with no new rule.
- The undo data itself, `undo_json`, is still not hashed (ADR 0009). Somebody who
  can write to the database could change what an undo would do. It is checked
  against the tool's schema and passes the Guard like any other call, so what
  they gain is a call the user has to click for and that is then recorded.
- The column has no foreign key. The row it names may age out first
  (`06-data-model.md` §2), and what remains is a true statement about the past.

## Alternatives considered

| Option | Why not |
| --- | --- |
| Update the old row's `status` | It breaks the chain at that row, or needs the row hashed again, which is what the chain exists to notice. |
| Put the link in `args_json` | It is hashed already, but the arguments would no longer be what the tool was called with. |
| Leave the link out of the digest | Removing it would hide that an action was taken back. |
| Match the undoing call by its arguments | Setting the volume to 40 twice is not an undo. |
