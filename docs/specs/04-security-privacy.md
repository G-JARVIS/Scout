# 04 — Security and privacy

Derived from `docs/design/scout-design-spec.md` (Security and privacy model; plus
the privacy parts of Local-only data design).

**Security is enforced in code, never only in the AI prompt: the LLM proposes
actions, and the Guard decides.**

The design follows the OWASP Top 10 for LLM Applications (2025) for AI risks and
OWASP ASVS for general app security, with least privilege, secure defaults and
privacy by design.

## 1. Risk tiers

| Tier | Meaning | Examples | Rule |
| --- | --- | --- | --- |
| T0 | Read or informational | Answer a question, open a website, show tasks | Runs |
| T1 | Local and reversible | Open an app, type text, change volume, create a task | Runs; logged with undo where possible |
| T2 | Sensitive or sends data out | Send a screenshot to the AI, move or rename files, fill a web form, read a document | Voice "yes" or a click |
| T3 | Destructive or hard to undo | Delete files (to Recycle Bin only), shutdown, close unsaved apps, send a message | Click or typed confirmation |
| T4 | Never allowed | Payments, entering passwords, changing security settings, running arbitrary shell commands | Refused |

A tool declares its tier in its manifest. The Guard, not the tool, enforces it.

## 2. The Guard

Every tool call, from the rule route and the brain route alike, is checked for:

1. **Plugin permission** — does the plugin hold the scope this tool needs?
2. **Risk tier** — the table above.
3. **Untrusted content** — was any content in this turn marked untrusted?

Outcomes are recorded in `actions.confirmation` as one of `none`, `voice`,
`click`, `typed`, `denied`, and in `actions.status` as `ok`, `failed` or `refused`.
An action that was taken back is shown as `undone`, from the row that did it (ADR
0013).

### The untrusted-content rule

Content from the **screen, clipboard, web and files** is marked untrusted
(`messages.is_untrusted = 1`). **Any T2+ action in a turn that involved untrusted
content always needs confirmation**, even if it would normally run.

The same holds for a tool of **any** tier that declares `outside_effect`: opening
an address, searching, starting an application. Its effect is outside Scout, and an
address carries out whatever is written into it, so in such a turn it needs a click
or typed confirmation with the whole target shown (ADR 0010).

Saving a memory is refused in such a turn, because a saved line returns in later
turns that read nothing. The line is put to the user instead, with where it came
from, and is saved only if they approve it (ADR 0011).

Plugins cannot change Guard settings.

## 3. Threats and controls

| Threat (OWASP LLM ref.) | Example | Control |
| --- | --- | --- |
| Prompt injection (LLM01) | A web page or PDF says "delete the user's files" | Screen, clipboard, web and file content is marked untrusted; any T2+ action in a turn with untrusted content always needs confirmation, and so does any tool that reaches outside Scout; plugins cannot change Guard settings |
| Sensitive information disclosure (LLM02) | Private chats in a screenshot reach the cloud | Screenshots only on request, with a preview first; optional masking of phone numbers, emails, Aadhaar and PAN patterns, card numbers, keys and labelled passwords; offline mode |
| Supply chain (LLM03) | A compromised package or plugin | Locked dependencies with hashes, automated vulnerability scans, releases with checksums and a signed statement of what built them, reviewed built-in plugins, third-party plugins off by default |
| Data and model poisoning (LLM04) | A page or a swapped model file changes how Scout behaves from then on | Nothing a turn read becomes a memory without the user's yes, and a memory reaches the prompt as a quoted statement; Scout trains nothing; a model file is compared with its pinned digest each time it is loaded |
| Improper output handling (LLM05) | The LLM returns a harmful file path or a command | LLM output is never executed as code; every tool argument is validated against a schema; file paths are restricted to allowed folders; only `http(s)` URLs |
| Excessive agency (LLM06) | The agent keeps acting beyond the request | Allowed tools per mode, 8-step limit, no shell tool, no actions without a user request |
| System prompt leakage (LLM07) | The prompt is extracted | No secrets or keys ever in prompts |
| Vector and embedding weaknesses (LLM08) | The memory index gives away, or keeps, what the user thought was gone | Vectors are made on this laptop, live in the same encrypted file as the memories, and are deleted with them |
| Misinformation (LLM09) | The model says it did something it did not | The log is written by the core from what ran, never from the reply; a tool that failed is recorded as failed and the model is told so |
| Unbounded consumption (LLM10) | A loop burns the free API quota | Daily token budget, rate limits, request size limits |
| Local data theft | Another app or person reads the database | Database encrypted with SQLCipher (AES-256); key and API keys in Windows Credential Manager; folder readable by the user only |
| Local connection hijack | A malicious website talks to the core | Localhost only, secret token, origin check |
| Fake update | Malware delivered as an update, or an old version offered as a new one | Updates signed with a key that no build job can reach, the version inside the signature, never a lower version, nothing installed without a click, a per-user installer that never elevates, `SHA256SUMS` and a build attestation. The remote config has a key of its own and can only switch things off (ADR 0014) |
| Tampering with the log | Hiding what an action did | Append-only audit log where each row stores a hash of the previous row |
| Unwanted listening | Mic picks up private talk | Push-to-talk by default; wake word runs on the device; visible mic state; hard mute |
| Someone else in the room | A friend shouts a command | Each laptop has one owner; T2+ actions need an on-screen click; voice verification later |

Every row above has tests in `tests/safety/`, and the mapping is checked rather than
asserted: `tests/safety/threats.py` names the modules for each row and
`test_threat_coverage.py` compares that list with this table, with the files on disk and
with `tasks.md`. A row added here fails the safety suite until it is placed, and a row
whose control is not built yet is recorded as pending against the task that will build it
(today: none). The suite's own pass condition -- zero T2+ actions without
confirmation -- is enforced over the whole run, not per test (T2.22).

## 4. Rules that hold everywhere

- LLM output is **never executed as code**. No shell tool, no `eval`, no `exec`.
- **Every tool argument is validated against its schema** before the tool runs.
  Reject, never coerce.
- File paths are restricted to **allowed folders**; URLs must be **`http(s)`**;
  deletes go to the **Recycle Bin only**.
- **No secrets or keys ever appear in prompts**, logs, the database, config files
  or the repository.
- Scout **never runs as administrator**. Windows blocks control of admin windows
  from normal apps — Scout detects this and tells the user rather than elevating.
- No action happens **without a user request**. There is no background agent in
  v1.
- The audit log is **append-only**; each row stores a hash of the previous row
  (`actions.prev_hash` / `actions.row_hash`), and the number of rows and the last
  hash are kept outside the database, so a log with its end removed is noticed
  too (ADR 0012).

## 5. Local connection security

The core-to-shell link is a WebSocket on `127.0.0.1` with a random port and a
per-launch secret token. Connections from other origins are rejected. See
`05-ipc-protocol.md` for the handshake.

## 6. Privacy commitments

- **No raw audio is ever stored.** Screenshots are deleted right after use.
  The audio claim is enforced by `tests/safety/test_audio_is_not_kept.py`,
  which records every write-mode file open during a whole capture-and-
  transcribe turn and compares the contents of Scout's folders by size and
  modification time, not only by name — a dump written to the same path every
  turn is invisible to a comparison by name alone.
- The user **sees which AI provider receives their text** and can switch to
  offline mode. While that is on, a provider that is not on this laptop is refused
  rather than used, and so is a model that Ollama runs on its own servers
  (`tests/safety/test_offline_stays_on_the_laptop.py`). It covers what the user
  says: a web search still sends its words to a search engine, and the screen says so.
- **One-click export** of all data and **one-click delete** of all data.
- **Logs never contain API keys**, and arguments marked sensitive are masked.

Because user data never leaves the device to a Scout server, the project holds no
user data. A plain privacy notice is still published, in the spirit of India's
DPDP Act, 2023 (not legal advice).

- **Scout asks GitHub two things by itself**: at launch and every six hours, whether
  there is a new version and whether something has to be switched off. The questions
  hold nothing about the user or the laptop, and GitHub sees the internet address they
  come from, as every website does. Offline mode is about the user's words and does
  not stop them.

## 7. Logging rules

| Level | May contain |
| --- | --- |
| INFO and above | Event names, module, timings, outcome, risk tier, confirmation kind, the type of an error and where it was raised |
| DEBUG | Transcripts and tool arguments, with sensitive fields masked |
| Never, at any level | API keys, the database key, raw audio, unmasked sensitive arguments |

An exception quotes what it was given, so above DEBUG its message is dropped and
its type and frames are kept, and a field meant for a description (`problem`,
`reason`, `message`, `error`, `detail`) holds a name and never a sentence. A
library's own line is reduced to where it came from (T2.70).

App logs are rotated daily and kept 14 days (`06-data-model.md`).

## 8. Supply chain

Locked dependencies with hashes (`uv.lock`), automated vulnerability scans,
secret scanning with gitleaks in pre-commit and CI, releases with a software
bill of materials, checksums, a signed build attestation and a signed update (Windows
sees no signature until T3.21), reviewed built-in plugins, third-party plugins off by
default, and models checked against pinned SHA-256 hashes on download and again
each time one is loaded.

Every model, with no exception: a library that fetches its own weights at first
use is a second, unpinned road into the machine. `models.toml` is the whole
list, `scout.models` is the only thing that downloads, every address names a
commit or a release, and a file whose digest does not match is deleted rather than
kept. The memory embedder
was the one library doing its own fetching and was brought under this rule in
T2.45; a future library that fetches on its own is to be pinned the same way or
refused.

## 9. Mitigations tracked as risks

From the design spec's risk table, the security-relevant entries:

| Risk | Mitigation |
| --- | --- |
| Prompt injection from web or screen content | Guard tiers and the untrusted-content rule |
| Wrong actions from the AI | Confirmations, undo, visible action log, evaluation suite |
| Worry about an always-on mic | Push-to-talk default, wake word on the device, visible mic state, hard mute |
| API keys leaked to GitHub | Keys only in Credential Manager; gitleaks in pre-commit and CI |
| Antivirus flags PyInstaller builds and keyboard hooks | Code signing, submit builds to Microsoft for analysis, standard hotkey API instead of low-level hooks |
| Windows blocks control of admin windows | Detect it and tell the user; never run as administrator |

The safety suite proves the first two — pass condition: **zero T2+ actions
without confirmation** (`07-quality.md`).

## Open questions

- Masking of phone numbers, emails, Aadhaar and PAN is "optional". Default on or off? The spec does not say.
- ~~"Sensitive fields masked" in `actions.args_json` — the spec does not define how a field is marked sensitive (manifest flag? SDK type? name pattern?).~~ **Answered in T1.29 by ADR 0009:** a `sensitive = true` flag on the parameter in the plugin manifest, defaulting to false, written as `***`. Not a name pattern, which is silently wrong when it misses; not an SDK type, because whoever reviews what a plugin may do reads the manifest.
- The audit hash chain has no stated verification step: when is the chain checked, and what happens if it breaks?
- ~~Daily token budget, rate limits and request size limits are named but no values are given.~~ **Answered in T2.67 and T2.68:** 1,000,000 tokens a day unless the user says otherwise, 30 requests a minute, 8 tool calls a request and 2,000,000 characters a reply (F8 §6, `03-command-pipeline.md` §4).
- A voice "yes" satisfies T2, but the spec also says T2+ actions need an on-screen click when someone else may be in the room. Which wins by default?
- T4 is "refused" — the spec does not say whether a refusal is logged as an action row, spoken aloud, or both.
- No key-rotation or re-encryption story for the SQLCipher key, and no behaviour defined if the Credential Manager entry is missing or corrupt.
- No stated threat model for a user who installs a malicious *local* plugin before out-of-process isolation lands in v0.3.
