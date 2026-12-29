# Tasks — Phases 0 to 3

Derived from `docs/design/scout-design-spec.md` (Feature set by release; Roadmap
and team plan) and the specs in this folder.

Phases map to the design spec's milestones:

| Phase | Milestone | Weeks | Features | Gate |
| --- | --- | --- | --- | --- |
| 0 | M0 Setup | 0 | — | CI green on an empty build |
| 1 | M1 v0.1 Core loop | 1 to 3 | F1–F9 | The team uses it daily; 70% success on the first 50 test commands |
| 2 | M2 v0.2 Friends beta | 4 to 6 | F10–F16 | Installer works on 3 friends' laptops; 80% success; zero unconfirmed risky actions |
| 3 | M3 v0.3 Public v1 | 7 to 10 | F17–F23 | All v1 targets met; signed release; demo video and README done |

**Owner roles:** `VC` Voice and core · `BD` Brain and data · `IP` Interface and
plugins · `All` everyone.

**Status values:** `Not started` · `In progress` · `Blocked` · `Done`.

Workflow for picking up a task is in `AGENTS.md`. `INF` in the feature column
means infrastructure with no feature ID of its own.

## Phase 0 — Setup (M0)

| ID | Task | Feature | Owner | Status |
| --- | --- | --- | --- | --- |
| T0.1 | Create the monorepo layout from `02-architecture.md` §5 | INF | All | Done |
| T0.2 | Python core project: `uv`, `pyproject.toml`, `uv.lock`, Python 3.12, `scout` package in a src layout | INF | VC | Done |
| T0.3 | ruff and `mypy --strict` config, pre-commit hooks, gitleaks | INF | BD | Done |
| T0.4 | Tauri 2 + React + TypeScript + Vite + Tailwind skeleton, ESLint, Vitest | INF | IP | Done |
| T0.5 | `ci.yml`: lint, typecheck, unit, integration, eval, dependency scan, secret scan | INF | BD | Done |
| T0.6 | `release.yml` and `nightly-eval.yml` skeletons on Windows runners | INF | VC | Done |
| T0.7 | `README.md`, `SECURITY.md`, `CONTRIBUTING.md`, `LICENSE` (MIT) and `.gitignore` | INF | All | Done |
| T0.8 | Each member obtains a provider key and stores it in Credential Manager | INF | All | Not started |
| T0.9 | Reference laptop set up; latency benchmark harness that can record per-stage timings | INF | VC | Harness done; reference laptop pending (T0.8)  |
| T0.10 | Event bus with typed events and an async publish/subscribe API | INF | VC | Done |
| T0.11 | Config module: `config.toml` loader plus `keyring` secret access | INF | BD | Done |
| T0.12 | Store module: SQLCipher open, migration runner, backup-before-migrate, migration `0001` with the full schema | INF | BD | Done |
| T0.13 | Logging with the masking rules from `04-security-privacy.md` §7 | INF | BD | Done |
| T0.14 | IPC message models in Pydantic plus the generated TypeScript types, with a CI check that they match | INF | VC | Done |
| T0.15 | Branch protection on `main`: pull request required, one approving review, CI must pass, no direct pushes | INF | All | Done |
| T0.16 | Commit-message hook, blocked-word checks for messages and file names, dependabot, pull request template, actions pinned to commit SHAs, `cargo audit` | INF | BD | Done |
| T0.17 | Commit `Cargo.lock` so the Rust tree is pinned like the other two | INF | IP | Done |
| T0.18 | Feature specs for F1 to F9 from a template, plus `tests/eval/commands.yaml` with the first 50 commands | INF | All | Done |

## Phase 1 — v0.1 Core loop (M1, F1–F9)

| ID | Task | Feature | Owner | Status |
| --- | --- | --- | --- | --- |
| T1.1 | Push-to-talk hotkey using the standard Windows hotkey API, not a low-level hook | F1 | VC | Done |
| T1.2 | Microphone capture with Silero VAD: 0.8 s silence stop, 30 s hard limit | F1, F2 | VC | Done |
| T1.3 | openWakeWord integration; on only when plugged in by default | F1 | VC | Done |
| T1.4 | Wake-word setting: bundled model, custom model, or off (`settings.wake_word`) | F1 | VC | Done |
| T1.5 | faster-whisper adapter, int8, base or small model | F2 | VC | Done |
| T1.6 | Speech-to-text adapter interface plus the opt-in Groq Whisper cloud implementation | F2 | VC | Done |
| T1.7 | Audio is discarded right after transcription, with a test that proves nothing is written | F2 | VC | Done |
| T1.8 | Hinglish vocabulary hints and the team's own recorded test clips | F2 | VC | Hints done; clips need the team |
| T1.9 | Ctrl+Space command box | F3 | IP | Done |
| T1.10 | Piper text-to-speech adapter with a mute toggle | F4 | VC | Done |
| T1.11 | Hard mute that stops capture and the wake word, with a visible mic state | F4 | VC | Done |
| T1.12 | Rule router: pattern and alias matching with the 0.85 confidence threshold, under 20 ms | INF | VC | Done |
| T1.13 | Plugin SDK minimum: `@tool`, `Context`, `Result` | F10 | IP | Done |
| T1.14 | Guard: risk tiers T0–T4, permission check, confirmation flows, decision logging | INF | BD | Done |
| T1.15 | Guard: untrusted-content rule and `messages.is_untrusted` propagation through a turn | INF | BD | Done |
| T1.16 | Tool argument validation against the declared schema; reject, never coerce | INF | BD | Done |
| T1.17 | LLM provider adapter with Gemini Flash and Groq, native function calling, streaming | INF | BD | Done |
| T1.18 | Agent loop: 8 steps, 60 s, stop after two failures, 10 s per tool | INF | BD | Done |
| T1.19 | Prompt builder: system rules, window title, mode, top 5 memories, last 6 turns, allowed tools only | INF | BD | Done |
| T1.20 | Clarifying question flow — one question, session stays open | F8 | BD | Done |
| T1.21 | `apps` plugin: launch applications | F6 | IP | Done |
| T1.22 | `web` plugin: open URLs, web and YouTube search, `http(s)` only | F6 | IP | Done |
| T1.23 | `system` plugin: volume, brightness, media keys, lock (T1); shutdown and restart (T3) | F7 | IP | Done |
| T1.24 | `dictation` plugin: clean-up (fillers, punctuation, optional Hinglish-to-English) and type into the focused window | F5 | IP | Done |
| T1.25 | IPC WebSocket server: localhost bind, ephemeral port, per-launch token handshake, origin rejection | INF | VC | Done |
| T1.26 | Orb overlay with all seven states | F9 | IP | Done |
| T1.27 | Tray icon and menu | F9 | IP | Done |
| T1.28 | Shell launches the core as a sidecar and restarts it on crash | F9 | IP | Done |
| T1.29 | Record `sessions`, `messages`, `commands` and `actions` rows for every request | INF | BD | Done |
| T1.30 | First 50 evaluation commands, 20 per person from daily use | INF | All | Not started |
| T1.31 | Benchmark every v0.1 stage against the latency budget on the reference laptop | INF | VC | Harness done; needs the reference laptop |
| T1.32 | Cancellation with Esc and with the spoken word "stop" | INF | VC | Done |
| T1.33 | Trainer for the custom "Hey Scout" model from synthetic speech, and the models-folder slot `wake_word = "bundled"` prefers; the trained file itself is built by `scripts/train_wake_word.py`, not committed | F1 | VC | Done |
| T1.34 | Wire the pipeline: trigger or typed text through transcription, the routes, the Guard, the plugins and the reply to the recorded rows; end-to-end test; measure the simple command end to end | F1–F9 | IP | Done |

## Phase 2 — v0.2 Friends beta (M2, F10–F16)

| ID | Task | Feature | Owner | Status |
| --- | --- | --- | --- | --- |
| T2.0 | Feature specs for F10 to F16 from the template, plus 30 more golden commands (10 Hinglish) in `tests/eval/commands.yaml` | INF | All | Done |
| T2.1 | `plugin.toml` manifest schema and validation, including `min_core_version` | F10 | IP | Done |
| T2.2 | Plugin host: discover, validate, load, and build `ctx` from granted scopes only | F10 | IP | Done |
| T2.3 | Permission approval UI showing requested scopes in plain words | F10 | IP | Done |
| T2.4 | `plugins` table: manifest, granted subset, SHA-256 recorded at install | F10 | BD | Done |
| T2.5 | Feed manifest phrases to the router and tool descriptions to the brain | F10 | VC | Done |
| T2.6 | Third-party plugins disabled by default, with an explicit enable step | F10 | IP | Done |
| T2.7 | `modes` plugin and `modes` table, including `allowed_tools_json` enforcement | F11 | IP | Done |
| T2.8 | Mode activation over IPC (`mode.activate`, `mode.changed`) | F11 | IP | Done |
| T2.9 | Mode timers through the scheduler (the 50-minute study timer) | F11 | VC | Done |
| T2.10 | `clipboard` plugin: read and write, content marked untrusted on read | F12 | IP | Done |
| T2.11 | `screen` plugin: mss screenshot, preview before sending, delete right after use | F12 | IP | Done |
| T2.12 | Masking of phone numbers, emails, Aadhaar and PAN patterns | F12 | BD | Done |
| T2.13 | Explain-screen flow with the T2 confirmation and the untrusted-content rule | F12 | BD | Done |
| T2.14 | `drafts` plugin: write to clipboard or a compose window; never send | F13 | IP | Done |
| T2.15 | `tasks` plugin and `tasks` table | F14 | IP | Done |
| T2.16 | Scheduler on APScheduler, `reminder.fired`, Windows notifications | F14 | VC | Done |
| T2.17 | `memory` plugin and the `memories` table: remember, recall, forget | F15 | BD | Done |
| T2.18 | fastembed embeddings in `sqlite-vec`, top-5 retrieval into the Brain's context | F15 | BD | Done |
| T2.19 | Save rules: only on "remember ..." or an approved proposal; no credentials | F15 | BD | Done |
| T2.20 | Memory panel plus "forget the last hour" | F15 | IP | Done |
| T2.21 | Startup briefing: greeting, open tasks, today's reminders | F16 | IP | Done |
| T2.22 | Safety suite: injected-instruction corpus and the zero-unconfirmed-T2+ assertion | INF | BD | Done |
| T2.23 | Evaluation suite to 100 commands: 60 English, 40 Hinglish, with recorded responses | INF | All | Done |
| T2.24 | PyInstaller core exe bundled inside the Tauri NSIS installer | INF | VC | Done |
| T2.25 | Install and test on three friends' laptops; collect failures | INF | All | Not started |
| T2.26 | Retention clean-up job for every data type in `06-data-model.md` §2 | INF | BD | Done |
| T2.27 | Store foundation: typed models and repositories per table, the audit log append-only in code, `--verify-audit`, retention on start and daily, export-all and delete-all, user-only ACLs on the data folder | F10–F16 | BD | Done |
| T2.28 | Three shipped modes (study, coding, focus) seeded by a migration, with the step schema, the optional-step rule and the Guard ceiling | F11 | IP | Done |
| T2.29 | Images to the provider adapter, so a screenshot can be explained | F12 | VC | Done |
| T2.30 | Build the provider from the settings and the `providers` table, type dictation through the guarded plugin path, and add `scout keys set` / `scout keys remove` | F5, F8 | VC | Done |
| T2.31 | Settle `type_text`'s tier (F5 §5 and §6 say T1, the manifest says T2) and enforce F5 §6's rule that a turn holding untrusted content may not dictate at all | F5 | BD | Done |
| T2.33 | `keys status`: which providers have a key stored, in the one form that cannot leak one | F8 | VC | Done |
| T2.34 | Make a started core work on a real machine: load the shipped plugin folder as well as the user's, initialise COM on the worker thread the capability runs on, ask the audio library for the interface it now returns, and pin a model the API still serves | F7, F8, F10 | VC | Done |
| T2.35 | The rule router answers "open the site where I practise coding problems" with `open_app`: a phrase with a free slot swallows a sentence meant for the brain | F6 | VC | Done |
| T2.36 | `commands.total_ms` records 1 ms for a brain turn that took 2.4 s; the timeline does not cover the brain route | INF | VC | Done |
| T2.37 | Mask the confirmation panel's copy of a sensitive argument, which ADR 0009 requires and the pipeline does not do: a dictated passage is shown in full today | F5, F13 | BD | Done |
| T2.38 | `draft.ready`, so that a draft whose argument is masked by T2.37 is still shown whole before it is delivered (F13 §6) | F13 | IP | Done |
| T2.39 | A confirmation the user denies on the brain route leaves no row in `actions`, though `confirmation` has a `denied` value and the dictation path writes one | F7 | BD | Done |
| T2.40 | Register the core to start at login with a per-user Task Scheduler entry, with no administrator rights | F16 | VC | Done |
| T2.41 | First-run onboarding: name, language, hotkey, microphone test, provider key or the offline choice, model download with progress, the privacy and permissions screen, and a demo command | F18 | IP | Done |
| T2.42 | The golden set has wordings no phrase reaches: "turn the volume down", "mute the volume", "next song", "shut down the laptop", "study mode", "awaaz kam karo", "gaana rok do", "screen lock kar do", "laptop band kar do", "work mode shuru karo", "youtube pe lofi laga do", "pune ka weather batao" (e004, e010, e011, e014, e016, e034, e035, h004, h006, h008, h010, h012, h013, h023). Each is listed in `tests/eval/test_routing.py` as a strict expected failure | F6 | VC | Done |
| T2.43 | A panel button (task Done or Cancel) runs a tool with no `commands` row, so it is outside the audit chain; `06-data-model.md` has no route value for a click | F14 | BD | Done |
| T2.45 | Pin the fastembed model in `models.toml` with a digest, or write the exception into `04-security-privacy.md`; today it is fetched and verified by fastembed | F15 | SC | Done |
| T2.46 | Run `scripts/train_wake_word.py` on a machine with the training extras and ship `hey_scout.onnx` in the installer; until then "bundled" falls back to "Hey Jarvis" | F1 | VC | Not started |
| T2.49 | Look at a real screenshot in the confirmation panel on a running build: T2.29's asset-protocol scope (`$LOCALDATA/Scout/cache/*.png`) and the `protocol-asset` feature are checked by `cargo clippy`, which passes, but nothing has drawn an actual picture through it yet | F12 | IP | Not started |
| T2.50 | Replace the 18 golden commands T2.23 took from the feature specs with wordings from the team's own daily use, and the Hinglish clips they were spoken from; a set written by the people who built the router tests the router | INF | All | Not started |
| T2.52 | The confirmation kind the shell sends is checked against the verdict (T2.22 fix): add the same check at the IPC boundary, so a frame with an impossible kind is dropped before it reaches a tool at all | F4 | BD | Done |
| T2.55 | Make the installed app start: shipped plugins read from the bundle and never from the user's folder, the installed shell's origin accepted, `hello` handed on so the briefing and setup status are sent, a logon entry that starts the shell and needs no administrator, the files the build left out, and a release step that runs the built core | F9, F10, F16 | VC | Done |
| T2.56 | What the core sends as it starts is sent before the shell has connected, and dropped: the open tasks, the plugin list with its approval requests, and any reminder that came due while Scout was off. Send them when the shell says `hello`, as the briefing is | F10, F14 | VC | Done |
| T2.57 | An update keeps Scout's own plugins approved when they match the build and ask for nothing new; the installer clears the old core's folder first | F10 | IP | Done |
| T2.58 | `memories.listed` is specified as sent once per connection and was only sent after a change, so the memory panel was empty until the first one. It goes out with the rest of the state when the shell connects | F15 | VC | Done |
| T2.59 | The retention job completes in a running core: it uses the store connection on the thread that opened it, and only the log files are removed on a worker thread. Before this SQLite refused the connection on every start, so nothing past its window was removed | INF | BD | Done |
| T2.60 | The confirmation panel names the action it is about: a question built from the tool's `ask` line, the plugin and tool under it, and the Guard's rule as a second line | F9 | IP | Done |
| T2.61 | A typed confirmation counts only when the word is `yes`: checked in the core, where the frame arrives, and mirrored in the panel, which takes "no" for a no | F9 | IP | Done |
| T2.62 | A plugin runs from the source that was approved: the host compiles the bytes it checked and writes no cache, and a user plugin holding compiled Python is refused with the file named | F10 | SC | Done |
| T2.63 | In a turn that has read untrusted content, a tool that reaches outside Scout (`open_url`, the searches, `open_app`) needs a click with the whole target shown, whatever its tier (ADR 0010) | F6 | SC | Done |
| T2.64 | A turn that has read untrusted content cannot save a memory: `remember` is refused there and the line is put to the user with its source instead, and memories reach the model in a message of their own (ADR 0011) | F15 | SC | Done |
| T2.65 | The test suite cannot act on the computer it runs on: launching, browsing, typing, sound, volume, brightness, power, the clipboard and the screen are refused in every suite, an attempt fails the test even where Scout caught the error, and the tests that build the core's own session run on a stand-in | - | SC | Done |
| T2.66 | A user's plugin cannot give a tool a lower tier than its permissions allow, and the approval screen lists the tools and says a plugin is not confined | F10 | VC | Done |
| T2.67 | One request may call eight tools however they are asked for, and a reply is bounded in time and in size | F8 | VC | Done |
| T2.68 | The daily token budget is kept in the database, starts again each day and always has a figure, and a minute holds 30 requests | F8 | VC | Done |
| T2.69 | Card numbers, keys and labelled passwords are masked before anything is sent, more ways of saying a password are refused as memories, and the preview holds all that would be sent | F12, F15 | VC | Done |
| T2.70 | Above DEBUG the log holds the type of an error and where it was raised, never its message, for Scout's own lines and for a library's | INF | VC | Done |
| T2.71 | The audit log notices when its newest rows are removed, and rows ageing out or two commands at once are no longer reported as tampering | INF | VC | Done |
| T2.72 | The core answers `data.export` and `data.erase`; deleting everything also removes the database file, its copies, the logs, the cache and the database key, and copies age out | F18 | VC | Done |
| T2.73 | Every release carries `SHA256SUMS` and a build attestation, and the publish step finds the files it is given | INF | VC | Done |
| T2.74 | A draft is typed only into the window that was in front when Scout asked, and one with a line break in it goes to the clipboard | F13 | VC | Done |

**What is left in Phase 2 is what a build cannot decide.** After the close-out,
the open rows are T2.25 (install it on three friends' laptops and collect the
failures), T2.46 (train the wake word on a machine with the training extras and
ship the model), T2.49 (look at a real screenshot in the confirmation panel on a
running build) and T2.50 (replace the golden commands written from the specs
with the team's own daily wordings). Every one of them needs a person, a
machine or a recording; none of them can be closed by writing code, which is
why they are the gate rather than a backlog. T2.57 is the exception: it came out
of running the installed app for the first time (T2.55). Seven others moved to Phase 3,
each with its reason in the row: they are features to add or releases to wait
for, not promises the beta is breaking.

## Phase 3 — v0.3 Public v1 (M3, F17–F23)

| ID | Task | Feature | Owner | Status |
| --- | --- | --- | --- | --- |
| T3.0 | Feature specs for F17 to F23 from the template, and the design system (`08-design-system.md`): colour, type, shape, orb, motion, sound, words and accessibility | F17–F23 | All | Done |
| T3.1 | `actions` hash chain: `prev_hash`/`row_hash` computation and a verification pass | F17 | BD | Done in T1.29 and T2.71 |
| T3.2 | Action log panel listing every action with tier, confirmation and outcome, live while a command runs, with a Verify button | F17 | IP | Done |
| T3.3 | Undo for reversible actions from `undo_json`, as a new row that names the old one (ADR 0013). A closed app is not reopened, because no tool closes one | F17 | BD | Done |
| T3.4 | Time the seven setup steps on a clean Windows 11 account against the ten-minute target; the wizard itself landed in T2.41 | F18 | IP | Not started |
| T3.5 | Settings panels: hotkeys, language, voice, reply length, humour, privacy controls | F18 | IP | Done |
| T3.6 | Provider key entry written straight to Credential Manager, never over IPC | F18 | IP | Done in T2.41 |
| T3.7 | Model download from pinned URLs with SHA-256 verification. Built in T1.2, T2.41 and T2.45: https only, checked before it is put in place and again when it is loaded. What was left was the voice, which was fetched from a branch and is now at a commit like the rest | F18 | VC | Done |
| T3.8 | The settings screen for exporting everything and deleting everything, with the typed word and the question about provider keys. The core answers both (T2.72) | F18 | BD | Done |
| T3.9 | `files` plugin: find and open (T1), move and rename (T2), delete (T3) | F19 | IP | Done |
| T3.10 | Path restriction to granted folders; deletes go to the Recycle Bin only, and a file it may be too small for stays where it is. The setting is `file_folders`; the screen for it is T3.32 | F19 | BD | Done |
| T3.11 | `browser` plugin: Playwright driving Windows' own Edge with a separate profile that is kept between tasks; banks, payment and government sign-in pages refused; "Sign out of all sites", and the profile in delete-everything. Decided in F20 §12 | F20 | IP | Done |
| T3.12 | Multi-step browser task flow with per-step T2 confirmations | F20 | BD | Done |
| T3.13 | Suggestions: at most one per command and one in ten minutes, silence counts as no | F21 | BD | Done |
| T3.14 | Ollama provider and the offline-mode switch | F22 | BD | Done, not yet tried against a real Ollama |
| T3.15 | Provider visibility in the UI and an offline-mode indicator | F22 | IP | Done |
| T3.16 | `metrics_daily` counters for commands, success rate, latency and tokens | F23 | BD | Done |
| T3.17 | Usage stats dashboard: commands a day, how many finished without a problem, the median time of each route, and tokens against the limit | F23 | IP | Done |
| T3.18 | Signed updates: look at launch and every 6 hours, on the channel the user chose, and install only after a click (ADR 0014). Tried with the real signing tool and throwaway keys; the installer itself has not been run | INF | VC | Done, waiting for the keys (`docs/release/keys.md`) |
| T3.19 | The signed remote config: features that can be switched off, the oldest supported version, and plugins to keep off | INF | VC | Done, waiting for the keys |
| T3.20 | `release.yml` signs the update and drafts the release, a person lets beta have it, and `promote.yml` gives the same files to stable after a week. The bill of materials is SPDX | INF | VC | Done, not yet run on GitHub |
| T3.21 | Code signing: apply to SignPath Foundation, which wants a project that has been released. The workflow asks it to sign the installer once `SIGNPATH_ORGANIZATION_ID` is set; signing the program files inside the installer is still to build | INF | VC | Not started |
| T3.22 | Manual release checklist run, demo video, README | INF | All | Not started |
| T3.23 | Per-release performance benchmark against every target in `07-quality.md` §2 | INF | VC | Not started |
| T3.24 | Privacy notice and the Astro website on GitHub Pages | INF | IP | Not started |
| T3.25 | The `anthropic` adapter (was T2.32). `ollama` was here too and is done in T3.14. **Moved:** the beta ships with `gemini` and `groq` working, and a second cloud provider is a choice the beta does not need to offer. | F8 | VC | Not started |
| T3.26 | `cargo audit` ignores three unmaintained zbus advisories that reach the lock through `notify-rust`'s Linux backend; drop the ignores when it moves to a maintained zbus (was T2.44). **Moved:** waiting on somebody else's release, and the code reached is a Linux backend Scout never runs. Since 2026-12-27 also RUSTSEC-2026-0724, a vulnerability in the zbus 5 that `tauri-plugin-notification` needs on Linux; drop that one when the plugin moves to zbus 6.9 or later. | F14 | SC | Not started |
| T3.27 | Drop the `--ignore-vuln CVE-2026-137940` from the dependency audit once a fixed Pillow ships; it reaches the tree through fastembed's image embedding, which Scout never uses (was T2.47). **Moved:** waiting on an upstream release, and the vulnerable path is one Scout does not call. | F15 | SC | Not started |
| T3.28 | An image channel for `openai_compat`, so a screenshot can be explained offline or on Groq: a data URL in an `image_url` part, behind a per-model flag rather than the adapter-wide `accepts_images = False` T2.29 left (was T2.48). **Moved:** explain-screen works on `gemini`, which is what the beta ships with; this widens it rather than enabling it. | F12 | VC | Not started |
| T3.29 | A mode for a while: "run focus mode for an hour" ends the mode after the hour, and one reminder at that moment replaces the mode's own timer (was T2.51). The reply says when it ends. Without a duration nothing changed | F11 | BD | Done |
| T3.31 | A level meter inside the setup wizard: "hold the key and watch the orb" proves the hotkey, not that the microphone works, and the capture pipeline is not running yet at that point (was T2.53). **Moved:** the wizard's microphone step works and names the device; a meter is reassurance, and it needs the capture path running before the wizard is done with it. | F18 | IP | Not started |
| T3.32 | The settings screen an installed Scout opens from the tray: every key `apply_setting` accepts, on the same path setup writes them (was T2.54). **Moved:** setup writes every setting the beta needs and the file is editable; a screen for changing them later is the next version's work, not this one's. | F18 | IP | Done |
| T3.30 | Scout offers to remember a lasting thing the user said in passing ("I use VS Code, how do I..."): by fixed rules on the user's own words, after the brain's answer, at most once an hour. Nothing is saved without a yes, and the switch for suggestions silences it | F15 | BD | Done |
| T3.33 | The interface rebuilt on the design system: the orb as a shader that follows the microphone and the voice, a side panel with the conversation and the live action log, the confirmation card, the settings screen and the setup screens. Takes in the interface half of T3.2, T3.5, T3.8 and T3.32. In eight parts, each a pull request: (1) design foundations, (2) sound levels and chimes, (3) the orb in its own window, (4) the main window, (5) the core half of settings, (6) the settings screen, (7) setup, (8) the mode editor. The settings include a language (Auto, English, Hinglish), which T3.37 needs, and humour on or off. Done: 1, 2, 3, 4, 5, 6 | F9, F17, F18 | IP | In progress |
| T3.34 | `list_tasks` hands the id of every task to the brain as `DETAIL`, so "cancel the bank one" can name the task it means. Before, only the sentence reached the brain, and a recording that already held the id hid that | F14 | BD | Done |
| T3.35 | A security review of the whole repository against `04-security-privacy.md` and the OWASP Top 10 for LLM applications, with a test for every row of the threat table, and a profile of start-up, idle memory and each stage. Three rows joined the table (LLM04, LLM08, LLM09). Idle memory set aside went from 1,558 MB to 168 MB | all | SC | Done |
| T3.36 | The core runs the wake word under F1 §4's four rules, follows the setting and the mute while it runs, and tells the shell what it is doing. **Off by default**, since on is an open microphone. Muting now also ends a recording, and a microphone that will not open is said. The tray showing it is T3.33 | F1, F9 | VC | Done |
| T3.37 | Transcription is about 1.3 s against 900 ms. Naming the language halves it (F2 §10), and needs the Hinglish clips of T1.8 to know what it costs | F2 | VC | Not started |
| T3.38 | Budgets for starting (under 6 s) and for idle memory (under 250 MB, or 90 MB without the speech models), checked by `scripts/bench_start.py` in CI and in the release. The reference laptop is still to be measured | INF | BD | Done |
| T3.39 | The packaged core stops with an access violation at the start once the speech models are installed, when the build packed an old Microsoft C++ runtime: PyInstaller takes `msvcp140.dll` from the first folder on `PATH`, which was a Java one with 14.29, and the speech engine needs a newer one. Pack the current runtime whatever is on `PATH`, and run the built core with the models before a release. **Blocks the first release** | INF | BD | Done |
| T3.42 | Model downloads have their certificate checked by Windows, after Python refused GitHub as "expired" on a laptop | INF | VC | Done |
| T3.41 | A development build runs the checkout's core, never a packed copy left in the build folder, which failed to load `sqlite-vec` | INF | VC | Done |

## Not scheduled

| ID | Task | Feature | Owner | Status |
| --- | --- | --- | --- | --- |
| — | Voice verification: enrol three phrases, `voice_profiles` table, required for T2 | F24 | — | Not started |
| — | Out-of-process isolation for third-party plugins over JSON-RPC | F10 | — | Not started |
| — | MCP client support with a user-set risk tier per tool | F10 | — | Not started |

The design spec places out-of-process isolation and MCP support "from v0.3" but
lists neither in the M3 scope (F17–F23). They are kept here until a phase is
chosen.

## Open questions

- Phase 2 and 3 totals assume the P1 and P2 features ship. If time runs short, the design spec's priorities drop F20–F23 first — no task-level contingency is defined.
- Ownership of the IPC layer, the event bus split, the router and the Guard is inferred from the role table; the design spec does not assign IPC to any role. T0.14, T1.25 and T2.5 are assigned by adjacency and may need rebalancing.
- The design spec has no task for writing the privacy notice before the beta, only before the public release — friends receive a build in Phase 2 with no notice published.
- No task covers crash reporting, although "99% of sessions without a crash" is a v1 target and no telemetry leaves the device.
- Phase 1 contains no `memory` work, but the prompt builder in T1.19 needs the top 5 memories. Either T1.19 ships with an empty memory set, or part of T2.17/T2.18 moves into Phase 1.
