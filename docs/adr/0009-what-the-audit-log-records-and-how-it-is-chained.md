# 0009 — What the audit log records, and how it is chained

> Status: Accepted · Date: 2026-12-23 · Deciders: VC, BD
> Tasks: T1.29 · Supersedes nothing · Amended by ADR 0012 and ADR 0013

## Context

`06-data-model.md` describes `actions` as an append-only audit log with
`prev_hash`/`row_hash` forming a tamper-evident chain, and then lists two gaps
in its own open questions:

> `actions.row_hash`: the hashing input (which columns, which order, which
> encoding) and the algorithm are not specified. Neither is how the chain starts
> (`prev_hash` of the first row).

`04-security-privacy.md` leaves a third:

> "Sensitive fields masked" in `actions.args_json` — the spec does not define
> how a field is marked sensitive (manifest flag? SDK type? name pattern?).

None of the three can be left open by code that writes the rows. A chain whose
input is "whatever the writer passed" is not tamper-evident, because a second
writer hashing the same row differently makes the chain unverifiable without
anyone tampering with anything.

## Decision

### What is hashed

`row_hash` is the SHA-256, hex-encoded, of this UTF-8 JSON object:

```json
{"args_json":…,"command_id":…,"confirmation":…,"created_at":…,"error":…,
 "id":…,"plugin_id":…,"prev_hash":…,"risk_tier":…,"seq":…,"status":…,"tool":…}
```

- **Keys sorted**, separators `,` and `:` with no spaces, `ensure_ascii` off.
  One canonical form, so two writers in two languages agree.
- **Every column the row asserts**, including `prev_hash`, which is what makes
  it a chain rather than a list of independent digests.
- `undoes` is hashed when it is set (added by ADR 0013).
- `undo_json` is **not** hashed. It is written for the undo feature and may be
  rewritten; that an action was undone is a row of its own (ADR 0013), and that
  is the fact being attested.
- Nulls are JSON `null`, not the empty string: a row with no error and a row
  whose error is `""` are different rows.

### How the chain starts

The first row's `prev_hash` is the empty string. Not 64 zeros: a digest-shaped
value invites being read as a digest, and `""` can only mean "there was nothing
before this".

### How a field is marked sensitive

A `sensitive = true` flag on the parameter, in the plugin manifest.

- Not a **name pattern**: a pattern that matches `password` misses `pw`, `pin`
  and `otp`, and a pattern that matches those matches `pinned` too. A rule that
  is sometimes right is worse here than one that is always explicit, because
  the failure is silent.
- Not an **SDK type**: the person deciding whether to install a plugin reads
  its manifest, and what is masked should be visible in the same place as what
  the plugin may do.
- The default is `false`, so a plugin author who thinks about it gets masking
  and one who does not gets a log entry they can read while debugging. The
  alternative default — mask everything unless told otherwise — produces an
  audit log of `***` that nobody can use to answer "what did it actually do".

A masked value is written as `"***"`, not as a truncation or a hash: a hash of
a short value is a value anyone can recover from a dictionary of short values.

## Consequences

- The chain can be verified by anything that can read the table and compute
  SHA-256. `verify_chain` does it in one pass and reports the first row whose
  digest does not match, rather than only that the chain is broken somewhere.
- Masking depends on the manifest being right. A plugin that forgets the flag
  writes a real value into the log; the review checklist for a plugin gains
  "are the sensitive parameters marked?".
- `dictation.type_text` is marked sensitive: it types whatever was said, and
  what was said may be a password, a one-time code or a medical detail.
- A row cannot be corrected later. A mistake is a new row, which is what
  append-only means; the two spec questions above are now closed in
  `06-data-model.md` and `04-security-privacy.md`.

## Alternatives considered

| Option | Why not |
| --- | --- |
| Hash the whole row as SQLite stores it | Ties the digest to SQLite's text affinity and column order; a migration that reorders columns would break every historical digest. |
| HMAC with the database key | The database is already encrypted with that key: an attacker who can read the rows to alter them has the key, so the HMAC adds work without adding a guarantee. |
| Sign rows with a per-install key | Meaningful only if the private key lives somewhere the core cannot reach, which on a single-user desktop it cannot. Worth revisiting if Scout ever reports to a server. |
| Merkle tree over rows | Useful for proving a subset without the whole log, which nothing in v0.1 asks for. A linear chain is verifiable in one pass. |
