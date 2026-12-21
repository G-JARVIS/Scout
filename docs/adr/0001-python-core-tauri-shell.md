# ADR 0001 — Python core with a Tauri shell

- **Status:** Accepted
- **Date:** 2026-12-21
- **Source:** `docs/design/scout-design-spec.md` → System architecture, Tech stack
- **Specs:** `docs/specs/02-architecture.md`, `docs/specs/05-ipc-protocol.md`

## Context

Scout needs two very different capabilities at once:

- **Work:** microphone capture, voice activity detection, wake word, speech-to-text,
  LLM function calling, Windows UI automation, encrypted SQLite, embeddings,
  scheduling. The mature, free libraries for all of these are Python.
- **Interface:** a floating orb overlay, a tray icon, chat and action-log panels,
  settings and onboarding — plus a signed auto-updater and a small installer, on a
  machine with 8 GB of RAM.

No single runtime is good at both. Python desktop UI toolkits cannot produce the
orb or the updater story; a Rust or TypeScript core would mean reimplementing or
binding the entire speech and automation stack.

Two further constraints shape the split:

- Windows UI automation needs the **user's own desktop session**, so the worker
  cannot be a Windows service.
- The target group has 8 GB laptops, so a Chromium-per-app shell is expensive.

## Decision

Run **two local processes per Windows user**:

1. **Core service** — Python 3.12 with asyncio. All the work: audio, speech,
   router, brain, Guard, plugin host, memory, scheduler, store, metrics. Starts at
   login as a normal per-user process, **never as administrator**.
2. **Desktop shell** — Tauri 2 + React + TypeScript. Tray, orb, panels, settings,
   onboarding. It launches the core as a **sidecar** and restarts it if it
   crashes.

They talk over a **WebSocket on 127.0.0.1** with a random port and a per-launch
secret token, exchanging typed JSON validated on both sides
(`docs/specs/05-ipc-protocol.md`). Packaging is PyInstaller for the core exe,
bundled inside a Tauri NSIS installer, so the user installs one thing.

## Consequences

**Good**

- Each side uses the ecosystem it is best at; no reimplementation.
- Tauri gives a small installer and a built-in signed updater for free.
- The UI can crash or be restarted without losing in-flight work, and vice versa.
- A clear, inspectable boundary: the Guard and all PC access sit in the core, and
  the UI can only ask.

**Bad / costs**

- Two toolchains, two lock files, two sets of checks, a two-stage build.
- A local socket is an attack surface. It is mitigated by localhost-only binding,
  origin rejection and a per-launch token, and those mitigations must be tested
  (`docs/specs/04-security-privacy.md`).
- Message schemas exist twice — Pydantic in the core, TypeScript in the shell —
  and must be kept in step.
- Antivirus software is suspicious of PyInstaller builds; code signing is needed
  earlier than it otherwise would be.
- Process lifecycle work the team owns: sidecar start, crash restart, orphan
  cleanup, version skew between shell and core.

## Alternatives considered

| Alternative | Why not |
| --- | --- |
| Electron shell | Larger installer and higher memory use on an 8 GB laptop; the design spec keeps it only as a fallback. |
| Single Python process with a Python UI toolkit | No credible path to the orb overlay, the tray polish, or a signed auto-updater. |
| Single Rust or TypeScript application | Would require rebuilding or binding faster-whisper, Piper, openWakeWord, pywinauto and the rest. Weeks of work for no product gain. |
| Core as a Windows service | UI automation needs the interactive desktop session; a service cannot reach it. |
| In-process embedding (Python inside Rust via PyO3) | Couples crashes and release cycles, and loses the ability to restart one side alone. |

## Notes

If Tauri proves unworkable on a target machine, the fallback is Electron with the
same process split and the same IPC protocol — the split survives that switch. A
switch is recorded as a new ADR.
