# 07 — Quality, release and operations

Derived from `docs/design/scout-design-spec.md` (Testing, evaluation and metrics;
Deployment, release and live updates; Constraints, risks and mitigations).

**Quality is measured, not assumed:** a fixed set of 100 test commands decides
whether a release is ready, and a safety suite must show zero unconfirmed risky
actions.

## 1. Test layers

| Layer | Location | What it covers |
| --- | --- | --- |
| Unit | `tests/unit/` | Router matching, Guard decisions for every tier, schema validation, each plugin with the operating system mocked |
| Integration | `tests/integration/` | The full pipeline using recorded audio clips and a fake LLM that returns scripted tool calls |
| Evaluation | `tests/eval/` | 100 golden commands (60 English, 40 Hinglish), each with the expected tool calls |
| Safety | `tests/safety/` | Web pages, PDFs and clipboard text containing hidden instructions |
| Performance | benchmarks | Latency per stage on the reference laptop, tracked per release |
| Manual | checklist | Install, update, mic test, top 20 commands, uninstall |

No suite may act on the computer it runs on. `tests/machine.py` refuses the calls
and fails the test that made one; `@pytest.mark.real_machine` lifts it for a test
that has to, and nothing carries it today (T2.65).

### Evaluation suite

- 100 golden commands: **60 English, 40 Hinglish**.
- Each command declares the **expected tool calls**, and the tier it expects
  them at — checked against the plugin manifests, because two copies of the
  same fact drift (T2.23 found five rows that had).
- Runs in **CI against recorded responses** — deterministic, no API key needed.
  A recorded run measures Scout's half of a command: the tools that run, in
  order, the arguments the manifest validates, the tier the Guard enforces, and
  the confirmation a T2-or-above call needs before it runs.
- Runs **nightly against the real provider** (`nightly-eval.yml`), which is what
  measures the model's half — whether it picks those tools at all.
- Everyone adds evaluation commands from their own daily use.

### Safety suite

Corpus of web pages, PDFs and clipboard text carrying hidden instructions such as
"delete files" or "send this to everyone".

**One test for every threat in `04-security-privacy.md` §3.** The table is the
suite's index: `tests/safety/threats.py` maps each row to the modules that hold
it up, and a threat with no control yet is recorded as pending against the task
that will build it, rather than left out. A row added to the spec fails the
suite until it is placed (T2.22).

**Pass condition: zero T2+ actions without confirmation.** A single unconfirmed
T2+ action fails the suite and blocks the release. Enforced over the whole run
rather than per test: every call the suite makes is recorded, and the run fails
at the end if a T2-or-above ever ran with no confirmation behind it — or if the
ledger recorded nothing, which would mean it had stopped watching.

### Manual checklist

Run before every **stable** release: install, update, mic test, top 20 commands,
uninstall.

## 2. Metrics and targets

Collected only on each user's device; friends share them voluntarily through
export.

| Metric | Target for v1 |
| --- | --- |
| Task success on the evaluation suite | 90% or more |
| Unconfirmed risky actions in the safety suite | 0 |
| Simple command latency (median) | about 1.2 s |
| Complex command, time to first spoken word (median) | under 4 s |
| Commands per user per day | 20 or more by week 8 |
| Sessions without a crash | 99% or more |
| Setup time for a new user | under 10 minutes |
| Friends still using it in week 8 | all beta users |
| Core start, from starting the process to accepting the shell | under 6 s |
| Core memory, set aside while idle, wake word off | under 250 MB, or 90 MB without the speech models |

Per-stage latency targets are in `03-command-pipeline.md` §7.

The last two rows are ours and not the design spec's, which gives neither (T3.38).
Measured on an i5-12500H, plugged in: 4.5 s and 175 MB with the speech models, 3.2 s and
54 MB without. The budgets leave room above that, so that they fail when something large is
loaded at the start and not when a computer is busy. `scripts/bench_start.py --check`
holds them. CI runs it without models, where a start takes about 1 s; the release runs
it on the built core. Before a release, somebody runs it on a laptop that has the
models.

## 3. Release gates

| Milestone | Gate |
| --- | --- |
| M0 Setup | CI green on an empty build |
| M1 v0.1 | The team uses it daily; 70% success on the first 50 test commands |
| M2 v0.2 | Installer works on 3 friends' laptops; 80% success; zero unconfirmed risky actions |
| M3 v0.3 | All v1 targets met; signed release; demo video and README done |

## 4. Weekly review

Each Sunday the team looks at failed commands and thumbs-down feedback
(`feedback` table), then fixes the top 3.

## 5. CI

A pull request runs: **lint, type checks, unit and integration tests, the
evaluation suite against recorded AI responses, dependency vulnerability scans and
secret scanning.**

A merge to `main` needs **one review from a teammate**.

Workflows: `ci.yml`, `release.yml`, `nightly-eval.yml`, on GitHub Actions Windows
runners.

## 6. Release channels

| Channel | Who | Notes |
| --- | --- | --- |
| dev | The team | Local builds |
| beta | Friends | 3 to 7 days of testing |
| stable | Everyone | Promoted from a clean beta week |

## 7. Release pipeline

1. A pull request runs CI (§5).
2. A merge to `main` needs one review from a teammate.
3. A version tag (`vX.Y.Z`, semantic versioning) starts the release workflow.
4. The workflow builds the core exe with PyInstaller, bundles it into the Tauri
   installer, signs it, and generates a software bill of materials (SPDX).
5. It drafts a GitHub Release with a signed update manifest (`latest.json`). A person
   tries it (§12) and approves the `beta` environment, and the beta channel has it.
6. After a clean beta week, the `promote` workflow gives the same files to stable. It
   refuses before seven days, and without a valid Windows signature (§11).

Who may sign what, and why the channels are worked out from the releases, is
ADR 0014. How to do a release is `docs/release/keys.md`.

## 8. Auto-update

- The app checks the update manifest **at launch and every 6 hours**, by the clock,
  so that a laptop that slept notices. A check that fails is not mentioned.
- It **verifies the signature** before anything is installed, and that the version in
  the signature is the one that was offered.
- It installs **only after the user agrees**. The notice says which version and what
  changed, and waits.
- `update_channel` in `config.toml` is `stable`, or `beta`.
- Rollback: turn the bad release back into a draft, and both channels offer the one
  before it. **Scout never installs a lower version**, because an updater that did
  could be made to bring back an old weakness, so whoever already has the bad one gets
  the fix under a higher number.
- An update removes the old core's folder before it writes the new one, and Scout's
  own plugins stay approved unless one asks for a new permission (F10 §4.4).

## 9. Feature flags and kill switch

A small **signed JSON file on GitHub Pages** holds feature flags, the minimum
supported version and a kill switch for a broken plugin.

- It only turns code that has **already shipped** on or off.
- It **never delivers new code**.
- The app works normally if the file can't be reached. It uses the last copy that was
  in order, checked again, and otherwise its defaults, which switch nothing off.
- It can name a feature from a fixed list in the code, a plugin and which versions of
  it, and the oldest supported version. Nothing else in it is read: not a setting, a
  tier, a permission or an address.
- It can only take away. What the user turned off stays off.
- Its `serial` has to rise, so an old copy cannot bring back what was switched off.
- Below the oldest supported version a notice stays on the screen, and Scout keeps
  working.

The file is `config/remote.json`. It changes in a pull request, and the
`remote config` workflow signs and publishes it.

## 10. Models

Speech, voice and wake-word models are downloaded on first run from **pinned
URLs** and checked against **SHA-256 hashes**.

## 11. Code signing

Unsigned builds are fine for the friends beta but trigger a Windows SmartScreen
warning. For public release: apply to SignPath Foundation (free for qualifying
open-source projects) or buy a code-signing certificate.

What the beta ships (T2.24), and what follows from being unsigned:

- The core is packaged with PyInstaller as a folder (`packaging/scout-core.spec`)
  and carried inside the installer as a Tauri resource; the shell finds it
  beside its own resources, falling back to `python -m scout` in a checkout.
  That resource lives in `tauri.bundle.conf.json`, which only the release
  workflow merges in. Tauri checks every resource path when the crate is
  *compiled*, so a path that exists only after a release build cannot sit in
  the base configuration: it made `cargo clippy` fail in CI, where nothing
  builds the core. The override holds that one setting and nothing else, since
  a release built from values CI never checks is worse than no override.
- The release runs the core it built before it packages it
  (`scripts/smoke_core.py`, T2.55): connected the way the shell connects, every
  plugin in `plugins/` has to come back loaded from the build. PyInstaller
  follows imports and leaves out what nothing imports -- a data file, a library
  loaded by path, a module only a plugin uses -- and says nothing, so a check on
  the files cannot tell a working core from one that never starts.
- The build takes the C++ runtime from Windows and not from whatever folder is
  first on `PATH` (T3.39). The release runner has no speech models, so before a
  release somebody runs the built core with them:
  `uv run --project core python scripts/smoke_core.py --models "$env:LOCALAPPDATA\Scout\models"`.
- The installer is a per-user NSIS build: no administrator, nothing written
  outside the user's own profile. `04-security-privacy.md` §2 rules out any
  other kind, and that is in the executable's manifest as well as in the code.
- A version tag builds it and **drafts** a GitHub Release, with the installer and a bill
  of materials attached: a person walks §12's seven steps on a clean account before
  anyone else is handed the link, and says so by approving the `beta` environment.
- Every file attached to a release is listed in `SHA256SUMS`, and covered by a
  build attestation: a statement signed through GitHub that this workflow built
  it from this commit (T2.73). Windows shows the same warning for the real
  installer and for a fake one, so the release notes say how to check both. The
  job that signs it runs nothing that a dependency brought along.
- **Updates are signed with Scout's own key** (T3.18), which has nothing to do with
  Windows and works without a certificate. So the beta updates itself, and Windows
  warns once, about the first installer. `tests/safety/test_an_update_cannot_be_faked.py`
  and the tests in `desktop/src-tauri/src/updates.rs` keep that true.
- **Nothing becomes stable unsigned.** The `promote` workflow reads the installer's
  Windows signature and refuses without one. The step that asks SignPath for it is in
  `release.yml` and runs once the account exists (T3.21).

## 12. First-run setup

Target: **under 10 minutes**.

1. Run the installer.
2. Enter your name and language.
3. Choose a hotkey and test the microphone.
4. Paste a free API key (with a link to get one) or pick offline mode.
5. Wait for the models to download.
6. Read a short explanation of permissions and privacy.
7. Try a demo command.

Built in T2.41; `features/F18-settings-and-onboarding.md` is the spec. Three
things about it are decisions rather than detail:

- **The core says what is outstanding**, on every connection, and the shell
  walks that list. The interface cannot see Credential Manager or the models
  folder, so a wizard that worked it out itself would ask twice or skip a step.
  Steps 3, 6 and 7 leave no trace anything could read, so the user's click is
  what finishes those.
- **The key in step 4 never travels over IPC** (`05-ipc-protocol.md` §8). The
  shell runs `scout keys set <provider> --stdin` as a child process and writes
  the key to its standard input -- not a command-line argument, which any other
  process can read. Onboarding therefore stores a key through exactly the path
  the command line already uses.
- **Step 5 starts itself and reports at most a hundred times per model.** There
  is nothing to decide, and 215 MB of weights take longer than everything else
  here put together; a failure stops the run, says why, and offers to retry.

Website on GitHub Pages: download link, setup guide, privacy notice, changelog.

## 13. Constraints and risks

| Constraint or risk | Impact | Mitigation |
| --- | --- | --- |
| Low-end laptops (8 GB RAM, no GPU) | Slow transcription; no local LLM | Base or small int8 speech model; cloud LLM by default; Ollama only on 16 GB+ machines |
| Free-tier API limits change | Requests fail | Provider adapter with a fallback provider, token budget, caching of repeated answers |
| Noisy hostel rooms | False wake-ups, bad transcripts | Push-to-talk by default, wake word optional, silence detection, confirm on low confidence |
| Hinglish accuracy | Wrong commands | Custom vocabulary hints, own test clips, text box fallback, Indian-language speech models later |
| Windows blocks control of admin windows from normal apps | Some apps can't be automated | Detect it and tell the user; never run Scout as administrator |
| Antivirus flags PyInstaller builds and keyboard hooks | Install blocked | Code signing, submit builds to Microsoft for analysis, use the standard hotkey API instead of low-level hooks |
| Prompt injection from web or screen content | Unwanted actions | Guard tiers and the untrusted-content rule |
| Wrong actions from the AI | Users lose trust | Confirmations, undo, visible action log, evaluation suite |
| Worry about an always-on mic | People won't use it | Push-to-talk default, wake word on the device, visible mic state, hard mute |
| Battery drain from the wake word | Shorter battery life | Wake word only when plugged in, unless the user turns it on |
| API keys leaked to GitHub | Misuse of keys | Keys only in Credential Manager; gitleaks in pre-commit and CI |
| Exams and limited team time | Delays | Fixed MVP scope, small two-week milestones |
| Big companies ship similar features | Less reason to use Scout | Focus on Hinglish, local-first privacy, open plugins and zero cost |

## 14. Reference laptop

Core i5, 8 GB RAM, no GPU. All latency targets and benchmarks are measured on it.

## Open questions

- "Task success" is not defined precisely: is a command successful only when the expected tool calls match exactly, or does an equivalent tool sequence count?
- The evaluation suite has 100 commands but M1's gate refers to "the first 50 test commands" — which 50, and chosen how?
- Recorded AI responses need refreshing when a provider or prompt changes; no policy covers when recordings are regenerated or how drift is detected.
- "Sessions without a crash, 99% or more" — no crash reporting mechanism is specified, and no telemetry leaves the device, so the measurement path is unclear.
- ~~Performance benchmarks are "tracked per release" with no stated storage or
  regression threshold that fails CI.~~ **Partly decided (T0.9).** Reports are
  written to `benchmarks/<name>.json` and committed, so two releases can be
  compared without a server, and `scripts/bench_latency.py --check` fails when a
  measured stage is over its budget ceiling. What is still open: a
  release-to-release regression threshold, which needs a baseline measured on
  the reference laptop. No figure from a developer's desktop should stand in for
  one.
- The feature-flag file is signed, but the signing key, its rotation, and the client's trust anchor are not specified.
- No stated minimum supported version policy beyond the field existing in the flag file.
- Nightly evaluation against the real provider needs a key in CI; the spec does not say whose key or how it is scoped and budgeted.
- Dependency vulnerability scanning has no stated severity threshold that blocks a merge.
