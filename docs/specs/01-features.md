# 01 — Features

Derived from `docs/design/scout-design-spec.md` (Feature set by release; Plugin
system → built-in plugins).

Priorities: **P0** must ship in that release, **P1** should ship, **P2** ship if
time allows. Risk tiers T0–T4 are defined in `04-security-privacy.md`.

## 1. Feature catalogue

| ID | Feature | What it does | Release | Priority | Risk tier |
| --- | --- | --- | --- | --- | --- |
| F1 | Activation | Push-to-talk hotkey by default; optional "Hey Scout" wake word detected on the device | v0.1 | P0 | — |
| F2 | Speech-to-text | English and Hinglish transcription, on the device by default | v0.1 | P0 | — |
| F3 | Text input | Ctrl+Space command box for noisy or quiet places | v0.1 | P0 | — |
| F4 | Spoken replies | Short voice replies with a mute toggle | v0.1 | P0 | — |
| F5 | Talk-to-type | Dictation into any focused app; removes fillers, adds punctuation, optional Hinglish-to-English | v0.1 | P0 | T1 |
| F6 | Open and search | Launch apps and websites, run web or YouTube searches | v0.1 | P0 | T0 |
| F7 | System controls | Volume, brightness, media keys, lock; shutdown and restart need confirmation | v0.1 | P0 | T1 / T3 |
| F8 | Chat and Q&A | Answers questions and asks a follow-up when a command is unclear | v0.1 | P0 | T0 |
| F9 | Orb and tray | Floating orb showing listening, thinking and acting states; tray menu | v0.1 | P0 | — |
| F10 | Plugin system | Local plugin folders with permission manifests | v0.2 | P0 | per tool |
| F11 | Workspace modes | User-defined modes that open a set of apps, sites and timers | v0.2 | P0 | T1 |
| F12 | Explain screen | Explains clipboard text or a screenshot, after showing what will be sent | v0.2 | P0 | T2 |
| F13 | Drafts | Writes emails and messages into the clipboard or a compose window; never sends on its own | v0.2 | P1 | T1 |
| F14 | Tasks and reminders | Voice-created tasks with Windows notifications | v0.2 | P1 | T1 |
| F15 | Memory | Remembers facts and preferences; user can view, edit and delete them | v0.2 | P1 | T0 |
| F16 | Startup briefing | Greeting, open tasks and reminders when Scout starts | v0.2 | P1 | T0 |
| F17 | Action log and undo | Panel listing every action, with undo for reversible ones | v0.3 | P0 | — |
| F18 | Settings and onboarding | Setup wizard, provider keys, hotkeys, privacy controls | v0.3 | P0 | — |
| F19 | Files | Find and open files; move, rename and recycle with confirmation | v0.3 | P1 | T1 / T2 / T3 |
| F20 | Browser tasks | Multi-step web tasks in a separate browser profile | v0.3 | P2 | T2 |
| F21 | Suggestions | At most one next-step suggestion after a task | v0.3 | P2 | T0 |
| F22 | Offline mode | Local LLM via Ollama plus local speech | v0.3 | P2 | — |
| F23 | Usage stats | Local dashboard of commands, success rate and latency | v0.3 | P2 | — |
| F24 | Voice verification | Only the enrolled owner's voice can run medium-risk actions | Later | — | — |

A dash in the risk-tier column means the feature performs no action the Guard
rates — it is activation, input, output or interface. "Per tool" means the tier
comes from each plugin's manifest.

## 2. Scope per release

**v0.1 — core voice loop (F1–F9).** All P0. Gate: the team uses it daily and 70%
success on the first 50 test commands.

**v0.2 — friends beta (F10–F16).** F10–F12 are P0, F13–F16 are P1. Gate:
installer works on 3 friends' laptops, 80% success, zero unconfirmed risky
actions.

**v0.3 — public v1 (F17–F23).** F17 and F18 are P0, F19 is P1, F20–F23 are P2.
Gate: all v1 targets met, signed release, demo video and README done.

**Later.** F24 voice verification — not in v1. See `00-product.md` §12.

## 3. Feature notes

Detail the design spec states explicitly; anything absent is an open question.

- **F1 Activation.** Push-to-talk is the default; the wake word is optional and runs on the device. Nothing is recorded before a trigger. Wake word only when plugged in, unless the user turns it on.
- **F2 Speech-to-text.** On the device by default (faster-whisper int8, base or small). Cloud transcription is opt-in. Audio is discarded right after transcription and never stored.
- **F3 Text input.** Ctrl+Space command box. Also the fallback when Hinglish transcription is unreliable.
- **F4 Spoken replies.** Short replies with a mute toggle; hard mute also covers the microphone.
- **F5 Talk-to-type.** Dictation route: the text is cleaned up (fillers removed, punctuation added, optional Hinglish-to-English) and typed into the focused window. The route ends there — no AI brain, no loop.
- **F6 Open and search.** Apps, websites, web and YouTube searches. Only `http(s)` URLs.
- **F7 System controls.** Volume, brightness, media keys and lock are T1. Shutdown and restart are T3 and need a click or typed confirmation.
- **F8 Chat and Q&A.** When a command is unclear Scout asks exactly one question and keeps the session open.
- **F9 Orb and tray.** The orb shows: idle, listening, transcribing, thinking, waiting for confirmation, acting, speaking.
- **F10 Plugin system.** Folder + `plugin.toml` manifest. Phrases feed the rule router; tool descriptions feed the LLM. See `02-architecture.md` §4.
- **F11 Workspace modes.** A mode opens a set of apps, sites and timers, and may restrict the allowed tool set (`modes.allowed_tools_json`).
- **F12 Explain screen.** Clipboard text or a screenshot, always with a preview of what will be sent. Screenshots are deleted right after use. Optional masking of phone numbers, emails, Aadhaar and PAN patterns.
- **F13 Drafts.** Writes into the clipboard or a compose window. Scout never sends on its own — sending is T3.
- **F14 Tasks and reminders.** Voice-created tasks, Windows notifications via the scheduler.
- **F15 Memory.** A memory is saved only when the user says "remember" or approves a proposed one. The user can view, edit and delete; "forget the last hour" is supported.
- **F16 Startup briefing.** Greeting by name, open tasks and today's reminders when Scout starts.
- **F17 Action log and undo.** Panel over the append-only `actions` table; undo uses `undo_json` where the tool marked itself undoable.
- **F18 Settings and onboarding.** Setup wizard, provider keys (stored in Credential Manager), hotkeys, privacy controls. Target: under 10 minutes — see `07-quality.md`.
- **F19 Files.** Find and open is T1; move and rename are T2 and need confirmation; deleting is T3. Paths restricted to granted folders; deletes go to the Recycle Bin only.
- **F20 Browser tasks.** Playwright in a separate profile, isolated from the user's main browser.
- **F21 Suggestions.** At most one next step after a task. Silence counts as no.
- **F22 Offline mode.** Ollama with a small local model plus local speech. Recommended only on 16 GB+ machines.
- **F23 Usage stats.** Local dashboard over `metrics_daily`: commands, success rate, latency.

## 4. Built-in plugins

Every skill, including these, is a plugin: apps, web, system, dictation,
clipboard and screen, drafts, tasks, memory, modes, files, browser.

## Open questions

- No feature ID maps to the rule router itself, the Guard, the event bus, the store or the IPC layer. They are architecture, but tasks still need owners — tracked in `tasks.md` under infrastructure IDs.
- F24 has no release target beyond "Later" and no priority or risk tier.
- The design spec does not say which features are available while offline mode (F22) is active, beyond "local LLM plus local speech".
- F13 Drafts: the spec does not define which compose windows are supported (Outlook? Gmail in a browser? any focused window?).
- ~~F19 Files: the set of folders allowed by default is not specified.~~ **Answered in T3.10:** Documents, Downloads and Desktop, until the user chooses others.
- F23 Usage stats: no definition of "success rate" at the feature level; `07-quality.md` defines it for the evaluation suite only.
- F11 Workspace modes: the spec gives "study mode" as the example with a 50-minute timer, but does not say whether modes ship pre-seeded or start empty.
