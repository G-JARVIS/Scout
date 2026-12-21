# ADR 0002 — Local encrypted SQLite, no server

- **Status:** Accepted
- **Date:** 2026-12-21
- **Source:** `docs/design/scout-design-spec.md` → Key decisions, Local-only data design
- **Specs:** `docs/specs/06-data-model.md`, `docs/specs/04-security-privacy.md`

## Context

Scout handles unusually sensitive material: transcripts of what the user says,
clipboard contents, screenshots, an audit log of everything it did on their
machine, and remembered facts about their life. The product promise is that this
stays on the laptop.

Constraints:

- **Zero running cost.** A student team cannot pay for hosted infrastructure.
- **No user data held by the project.** If there is no server, there is no breach
  to suffer, no data to subpoena and no compliance surface. The project publishes
  a privacy notice in the spirit of India's DPDP Act, 2023 regardless.
- **One owner per laptop.** A second Windows account must get completely separate
  data.
- **The database is on disk that other processes can read.** Windows file
  permissions alone are weak against another app running as the same user, or
  against a stolen laptop.
- Memory search needs vector similarity over a few thousand rows, on CPU.

## Decision

All user data lives in **one SQLite file** at
`%LOCALAPPDATA%\Scout\data\scout.db`, encrypted with **SQLCipher (AES-256)**,
with **user-only folder permissions**. One Windows account means one Scout
profile. **Nothing is synced in v1.**

- The **database key and provider API keys live in Windows Credential Manager**,
  reached through `keyring`. The database stores `providers.secret_ref` — the
  *name* of a credential entry — and never a key.
- Vector search uses the **sqlite-vec** extension in the same file
  (`memory_vectors`, 384 dimensions, matching the fastembed model).
- Non-secret settings live in `%APPDATA%\Scout\config.toml`.
- Schema changes are numbered SQL migrations; the core **backs up the database
  before applying any migration** and records the version in
  `profile.schema_version`.
- Retention is enforced in the Store module per data type; raw audio is never
  stored and screenshots are deleted right after use.

## Consequences

**Good**

- No server, so no hosting bill, no server breach, no user data held by the
  project.
- One file is easy to back up, export as a JSON zip, and delete in one click —
  the privacy commitments become straightforward to implement.
- Encryption at rest covers the laptop-theft and nosy-process cases that file
  permissions do not.
- Relational data and vector search in the same transaction; no second datastore
  to keep consistent.

**Bad / costs**

- **No sync and no cloud backup.** If the laptop dies, the data is gone unless the
  user exported it. This is accepted for v1; encrypted sync across a user's own
  devices is v2.
- SQLCipher needs a native build that must be bundled with PyInstaller and
  verified on a clean Windows machine.
- `sqlite-vec` is an extension, so loading it is a startup dependency that can
  fail; memory search degrades if it does.
- Losing the Credential Manager entry means losing the database. There is no
  recovery path and no key escrow by design.
- Every query pays an encryption cost, and there is no server-side analytics —
  all metrics are local counters the user may choose to export.
- Cross-account use on a shared PC is impossible by construction, which is the
  intent but will surprise some users.

## Alternatives considered

| Alternative | Why not |
| --- | --- |
| Plain SQLite with NTFS permissions only | Does not protect against another process running as the same user, or a stolen disk. The data is too sensitive. |
| A hosted database with per-user sync | Costs money, creates a breach surface, and breaks the core promise. Directly contradicts "the project holds no user data". |
| Encrypted files on disk (no database) | Loses queries, indexes, transactions and the audit chain; the action log and metrics need SQL. |
| DuckDB or Postgres locally | Heavier than needed on an 8 GB laptop; no gain over SQLite at this data size. |
| Separate vector store (Chroma, FAISS on disk) | A second file to encrypt, back up, migrate and keep consistent with the memories table. |
| Windows DPAPI for the whole file | Works for secrets, but SQLCipher gives page-level encryption with SQLite semantics intact. DPAPI is still used indirectly, through Credential Manager, for the key itself. |
