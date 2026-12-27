# 02 — Architecture

Derived from `docs/design/scout-design-spec.md` (System architecture; Plugin
system; Tech stack; Repository structure).

## 1. Processes

Scout runs as **two local processes per Windows user**. There is no backend
server for user data.

| Process | Built with | Responsibility |
| --- | --- | --- |
| Core service | Python 3.12, asyncio | All the work: audio, speech, routing, brain, Guard, plugins, memory, scheduler, store |
| Desktop shell | Tauri 2 + React | Tray icon, orb overlay, chat and action-log panel, settings, onboarding |

- The core starts at login as a **normal per-user process, not a Windows
  service**, because UI automation needs the user's desktop session.
- The core **never runs as administrator** and never asks for elevation.
- The shell launches the core as a **sidecar** and restarts it if it crashes.

### Connection

WebSocket on `127.0.0.1`, a random port and a per-launch secret token.
Connections from other origins are rejected. Messages are typed JSON validated on
both sides. The full protocol is in `05-ipc-protocol.md`.

> *Figure (design spec): architecture · shell, core, external parts.* Only the
> Brain talks to the AI provider, and only Plugins touch the PC, always after the
> Guard.

## 2. Core modules

| Module | Responsibility | Package |
| --- | --- | --- |
| Event bus | Passes events (trigger, transcript, tool call, result) between modules | `core/scout/bus.py` |
| Audio | Microphone capture, voice activity detection, wake word | `core/scout/audio/` |
| Speech-to-text adapter | Local or cloud transcription behind one interface | `core/scout/stt/` |
| Router | Fast pattern matching for known commands | `core/scout/router/` |
| Brain | LLM provider adapter, agent loop, prompt building, clarifying questions | `core/scout/brain/` |
| Guard | Permission checks, risk tiers, confirmations, untrusted-content rule | `core/scout/guard/` |
| Plugin host | Loads plugins, checks manifests, gives each one only its granted APIs | `core/scout/plugins/` |
| Memory | Saves and retrieves facts, preferences and history | `core/scout/memory/` |
| Scheduler | Reminders and timers | `core/scout/scheduler/` |
| Text-to-speech | Spoken replies | `core/scout/tts/` |
| Store | Encrypted database, migrations, retention clean-up | `core/scout/store/` |
| Config and secrets | Settings file and Windows Credential Manager access | `core/scout/config/` |
| Metrics | Local counters for success rate and latency | (see open questions) |

### Module rules

- Modules talk through the **event bus**, not by importing each other.
- Only **Brain** talks to the AI provider.
- Only **Plugins** touch the PC, and only after the Guard.
- **Guard** is on the path of every tool call, from the rule route as well as the
  brain route. See `03-command-pipeline.md` §2.

## 3. Plugin system

Every skill, including the built-in ones, is a plugin: a folder with a manifest
that declares its tools and the permissions it needs. The core grants a plugin
only the APIs its approved permissions allow.

### Folder

```
plugins/youtube/
  plugin.toml      # manifest
  main.py          # tool functions
  tests/           # required for built-in plugins
```

### Manifest

```toml
id = "youtube"
name = "YouTube"
version = "0.1.0"
min_core_version = "0.2.0"
description = "Search and play videos on YouTube"
permissions = ["browser.open", "net:youtube.com"]

[[tools]]
name = "play"
description = "Search YouTube and play the top result"
risk_tier = 0
# What a confirmation asks, if this call ever needs one. Slots are parameters,
# and never a sensitive one. The description above is for the model.
ask = "Play {query} on YouTube"
# It sends something out, so a turn that read untrusted content asks (ADR 0010).
outside_effect = true
undoable = false
phrases = [
    "play {query} on youtube",
    "youtube pe {query} chalao",
    # A wording may carry the argument it means, where the words do not hold it
    # (T2.42). `args` is checked against `[tools.params]` when the plugin loads.
    { say = "play something", args = { query = "lofi" } },
]

[tools.params]
query = { type = "string", maxLength = 200 }
```

### Tool code

```python
from scout.sdk import tool, Context, Result


@tool("play")
async def play(ctx: Context, query: str) -> Result:
    url = ctx.web.search_url("youtube", query)   # only granted APIs exist on ctx
    await ctx.browser.open(url)
    return Result.ok(f"Playing {query} on YouTube")
```

`ctx` carries only the APIs the granted permissions allow — an ungranted API is
absent, not merely refused.

### Lifecycle

1. Discover the folder.
2. Validate the manifest.
3. Show the requested permissions.
4. User approves.
5. Load.

The `phrases` feed the rule router; the tool `description` fields feed the LLM.
A phrase is a wording, or a `{ say = "...", args = { ... } }` table where the
wording itself determines an argument.

### Permission scopes (v1)

`apps.launch`, `browser.open`, `browser.automate`, `system.audio`,
`system.display`, `system.power`, `clipboard.read`, `clipboard.write`,
`screen.capture`, `keyboard.type`, `fs.read:<folder>`, `fs.write:<folder>`,
`notify`, `net:<domain>`, `memory.read`, `memory.write`, `tasks`.

One more exists in code: `modes`, added in T2.3 for F11's workspace modes,
which the design spec's list predates. It is Scout's own -- a third-party
plugin still cannot declare a scope this list does not have, since a scope the
Guard does not know cannot be enforced (F10 §12).

`fs.read:granted` and `fs.write:granted` are the two file scopes with an API
behind them (T3.9): `ctx.files` to find and open, `ctx.file_changes` to rename,
move and recycle, both only in the folders the user chose in settings. A plugin
that names a folder of its own, `fs.read:Documents`, is still shown and approved
as such and is given no API.

A tool answers with one sentence, which is spoken and is all the brain reads. What
the brain's next step needs and nobody wants to hear, such as a file's address,
goes in `Result` data as `DETAIL` and is added to what the brain reads.

### Isolation

- v1: built-in and reviewed plugins run **inside the core**.
- From v0.3: third-party plugins run in a **separate process** talking to the core
  over JSON-RPC, so a crash or bad plugin cannot reach the core's memory or
  secrets.
- Third-party plugins are off by default.
- Plugins can never change Guard settings and never call another plugin's API
  directly.

### MCP

From v0.3 the core can act as an MCP client, so existing MCP servers appear as
plugins. Each MCP tool gets a risk tier set by the user, and the Guard still
checks every call.

### Built-in plugins

apps, web, system, dictation, clipboard and screen, drafts, tasks, memory, modes,
files, browser.

## 4. Tech stack

Every choice is free, runs on an 8 GB laptop, and has a fallback.

| Layer | Choice | Why | Fallback |
| --- | --- | --- | --- |
| Core language | Python 3.12, asyncio, uv for environments and lock files | Best AI and automation libraries | — |
| Data validation | Pydantic v2 | Typed messages and tool arguments | — |
| Desktop shell | Tauri 2 + React + TypeScript + Vite + Tailwind | Small installer, built-in signed updater, sidecar support | Electron |
| Orb animation | Canvas or WebGL, Framer Motion | Smooth, light on CPU | CSS animation |
| Core-to-UI link | WebSocket (Python websockets library) | Simple, two-way, local | Named pipes |
| Audio capture | sounddevice + Silero VAD | Reliable capture and silence detection | — |
| Wake word | openWakeWord with a custom "Hey Scout" model | Free, runs on the device | Picovoice Porcupine |
| Speech-to-text | faster-whisper (int8, base or small model) | Fast on CPU, offline | Groq Whisper (cloud, opt-in) |
| LLM | Provider adapter: Gemini Flash or Groq by default; Claude or OpenAI optional | Free tiers, fast responses, switchable | Ollama with a small local model |
| Agent loop | Own loop using native function calling | Easier to secure and explain than a heavy framework | LangGraph |
| Text-to-speech | Piper | Offline and fast on CPU | Edge TTS |
| Windows automation | pywinauto (UI Automation), keyboard, pycaw, screen-brightness-control, mss | Covers apps, typing, volume, brightness, screenshots | pyautogui |
| Browser automation | Playwright driving the Edge that ships with Windows, with a separate profile | Reliable, isolated from the user's main browser, and no browser to download | — |
| Storage | SQLite + SQLCipher, sqlite-vec | One encrypted file, no server | — |
| Embeddings | fastembed with a small model (384 dimensions) | Local memory search | Files pinned in `models.toml`; fastembed never downloads (T2.45) |
| Secrets | keyring (Windows Credential Manager) | OS-level protection | — |
| Scheduler and notifications | APScheduler, Tauri notifications | Reminders and timers | — |
| Packaging | PyInstaller (core exe) inside a Tauri NSIS installer | One installer for both processes | — |
| CI/CD | GitHub Actions on Windows runners | Free for public repos | — |
| Code quality | ruff, mypy, pytest, ESLint, Vitest, pre-commit, gitleaks | Standard checks, stops leaked keys | — |
| Website | Astro on GitHub Pages | Free landing page and docs | Vercel |

A fallback is used only if the primary choice fails on the reference laptop. Each
switch is recorded as a new ADR.

## 5. Repository structure

One monorepo, so a single pull request can change everything a feature touches.

```
scout/
  core/                         # Python core service
    scout/
      main.py                   # entry point, starts the event bus
      bus.py                    # event bus
      ipc/                      # WebSocket server, auth token, message schemas
      audio/                    # capture, VAD, wake word
      stt/                      # faster-whisper and cloud adapters
      tts/                      # Piper adapter
      router/                   # pattern and alias matching
      brain/                    # providers/, agent_loop.py, prompts/
      guard/                    # tiers, confirmations, untrusted-content rule
      plugins/                  # plugin host, manifest validation
      memory/                   # store, retrieval, embeddings
      scheduler/                # reminders and timers
      store/                    # SQLCipher access, migrations/, retention
      config/                   # settings and keyring secrets
      sdk/                      # public API for plugin authors
    pyproject.toml
    uv.lock
  plugins/                      # built-in plugins, one folder each
    apps/  web/  system/  dictation/  screen/
    drafts/  tasks/  memory/  modes/  files/  browser/
  desktop/                      # Tauri 2 + React shell
    src/                        # React: orb, panels, settings, onboarding
    src-tauri/                  # Rust: sidecar, tray, updater
  tests/
    unit/  integration/
    eval/                       # golden commands + recorded responses
    safety/                     # prompt-injection corpus
  docs/                         # design/, specs/, adr/, privacy notice
  website/                      # Astro landing page
  scripts/                      # dev setup, model download, release helpers
  .github/workflows/            # ci.yml, release.yml, nightly-eval.yml
  SECURITY.md  CONTRIBUTING.md  LICENSE  README.md
```

Every major design decision is recorded as a short ADR in `docs/adr/`.

## Open questions

- The core-module table lists **Metrics** but the repository tree has no `metrics/` package. Does it live under `store/` or get its own folder?
- The tree has no `guard/` tests folder and no place for the IPC schemas shared with the shell. Is the TypeScript side generated from the Pydantic models, or hand-written and kept in step? (See `05-ipc-protocol.md`.)
- The shell "restarts the core if it crashes" — no restart limit, backoff, or give-up behaviour is specified.
- Nothing states what happens if the core is already running when a second shell starts (second Tauri instance, or shell relaunch after an update).
- Plugin host: the spec does not define what happens when a plugin's `min_core_version` is newer than the running core — refuse to load, or warn?
- `sdk/` is the public API for plugin authors but no stability or versioning promise is stated for it.
- Third-party plugin isolation arrives in v0.3 over JSON-RPC; the spec does not say whether the v1 in-core plugin API and the out-of-process API are the same interface.
