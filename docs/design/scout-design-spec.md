# Scout — Product and Technical Design Spec

Dec 12, 2026 · @Jarvis

> This document is the source of truth for Scout. Every file under `docs/specs/`
> and `docs/adr/` is derived from it. Change this document first, then the
> derived specs.

## Overview

Scout is a voice-first desktop assistant for Windows. It turns spoken English or
Hinglish into real actions on the user's laptop and keeps all personal data on
that laptop only. Version 1 serves the builders and a few friends (3 to 10 daily
users) and doubles as a portfolio project.

### Goals for v1

- Useful daily: each user runs 20+ commands a day by week 8.
- Fast: simple commands finish in about 1.2 s; complex ones start speaking within 4 s.
- Safe: no risky or irreversible action without explicit confirmation, and every action is logged.
- Private: data is stored locally and encrypted. Only the text a request needs leaves the device, and only to the AI provider the user picked.
- Extensible: a new skill is one plugin folder, with no change to the core.
- Shippable: signed installer, auto-update, setup in under 10 minutes.

### Out of scope for v1

- Cloud accounts, sync or any server that stores user data.
- Payments, banking, or typing passwords on the user's behalf.
- A background agent that acts without being asked.
- macOS and Linux (after Windows is stable).
- Training custom AI models.

### Key decisions

| Decision | Choice | Reason |
| --- | --- | --- |
| Platform | Windows 10/11 first | Most of the target group uses it |
| User data | Encrypted SQLite on the device, one profile per Windows user | Privacy, zero server cost |
| AI models | User brings their own API key; provider is switchable; offline mode via Ollama | Free tiers, no billing system needed |
| Trust | Risk-tiered permissions, confirmations and an audit log | Prevents unwanted actions (OWASP "excessive agency") |
| Extensibility | Plugin folders with a permission manifest | Friends add skills without touching the core |

## Personality and wake word

Scout is a curious, loyal engineer friend: upbeat, brief, and always reports back
what it did. Personality shapes only its wording and voice; it never overrides
the Guard.

| Trait | How it shows |
| --- | --- |
| Brief | Replies in one or two sentences unless asked for more: "Done, Chrome is open." |
| Upbeat, not cheesy | Light humour when things go well; plain and clear when something fails |
| Curious helper | Asks one clarifying question when unsure; offers at most one next step |
| Honest | Says when it can't do something or isn't sure; never claims an action worked when it didn't |
| Bilingual | Answers in the language the user spoke, English or Hinglish |

**Wake word:** the default is "Hey Scout" (a custom openWakeWord model). Each user
can change it in settings: pick a bundled model (openWakeWord ships a pretrained
"Hey Jarvis"), train their own, or turn the wake word off and use push-to-talk
only. The choice is stored per user in the `settings` table (key `wake_word`).
Names of fictional characters are used only as personal wake words, never in
public branding.

**Personality settings:** voice, reply length (short or normal), humour on or off,
reply language.

**Name check:** several existing AI products already use the name Scout. It is
fine for v1 and the portfolio; before any public launch, check GitHub, domain and
trademark availability and consider a distinctive full name (for example,
ScoutDesk).

## Interface design

Scout should feel calm and well made. The details are in
`docs/specs/08-design-system.md`.

- **Colour:** dark first, near-black (`#0B0B0F`) with soft depth; a light theme second.
  One accent, an electric blue to violet gradient, used only for the orb, focus and
  primary actions. Everything else is a neutral grey.
- **Type:** Inter or Geist, four sizes only, generous line height, no all-caps.
- **Glass panels:** a subtle blur, 1 px hairline borders, corners of 12 to 16 px.
- **The orb is the hero:** it breathes when idle, reacts to the microphone's level when
  listening, pulses with the voice when speaking, and turns amber when it asks for a
  confirmation.
- **Motion:** 150 to 250 ms, ease-out, nothing bouncy, and "reduce motion" is respected.
- **Words:** calm and short. No emojis, no exclamation marks, no jargon.
- **Accessibility:** keyboard first, visible focus rings, WCAG AA contrast.
- **Sound:** one soft chime on wake and one on done. Both can be turned off.

## Users and daily use cases

Scout is built for three kinds of users in a small group, all on their own
laptops.

| User | Typical day | Most valuable features |
| --- | --- | --- |
| Student | Classes, assignments, notes, college portal, messages | Talk-to-type, study mode, reminders, drafts |
| Developer | VS Code, GitHub, docs, debugging | Explain errors, coding mode, quick search |
| Group member | Coordinates with friends, shares tips | Shared plugins, workspace modes |

### A typical day with Scout

| When | User says or does | What Scout does | Feature |
| --- | --- | --- | --- |
| Laptop starts | Logs in | Greets by name, reads open tasks and today's reminders | Startup briefing |
| Study time | "Study mode" | Opens notes, the college portal and focus music, starts a 50-minute timer | Workspace modes |
| Coding | "Explain this error" | Reads the clipboard (or a screenshot after a preview), explains and suggests a fix | Explain screen |
| Messaging | Holds the hotkey and speaks Hinglish | Types a cleaned-up message into the open chat window | Talk-to-type |
| Admin work | "Write a leave mail to my professor for Friday" | Drafts the email and opens it for review; the user sends it | Drafts |
| Quick tasks | "Volume 30", "open LeetCode", "lock" | Runs instantly, no AI call | Rule router |
| Recall | "What did I work on yesterday?" | Summarises yesterday's commands and notes | Memory |
| Planning | "Remind me to submit the DBMS assignment at 6" | Saves a task and shows a Windows notification at 6 pm | Tasks and reminders |
| After a task | Opens the assignment file | Offers one next step: "Start a focus timer?" | Suggestions |

## Feature set by release

v0.1 delivers the core voice loop, v0.2 makes it useful every day for the friends
beta, and v0.3 is the polished public v1. P0 = must ship in that release,
P1 = should ship, P2 = ship if time allows. Risk tiers T0 to T4 are defined under
Security and privacy.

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

## End-to-end command workflow

Every request takes one of three routes: dictation, the rule router for known
commands, or the AI brain for everything else. Every action, from any route,
passes the Guard before it runs.

> *Figure: command workflow · 3 routes, 1 Guard.* Dictation ends after typing;
> known commands skip the AI but not the Guard; the Brain loops until the task is
> done or hits 8 steps.

1. **Trigger.** The hotkey is held, the wake word is heard on the device, or the user types in the command box. Nothing is recorded before a trigger.
2. **Capture.** Audio is recorded until the hotkey is released or 0.8 s of silence (voice activity detection). The limit is 30 s.
3. **Transcribe.** Speech-to-text runs on the device by default; cloud transcription is opt-in. The audio is discarded right after.
4. **Dictation route.** In dictation mode, the text is cleaned up and typed into the focused window. Done.
5. **Rule route.** Known commands ("open Chrome", "volume 30") are matched by patterns and aliases. A match with confidence of 0.85 or more goes straight to the tool, with no AI call.
6. **Brain route.** Anything else goes to the LLM with: system rules, active window title, current mode, the top 5 relevant memories, the last 6 turns, and only the tools allowed in this mode. If the request is unclear, Scout asks one question and keeps the session open.
7. **Guard.** Each tool call is checked: plugin permission, risk tier, and whether it came from untrusted content. T0 and T1 run, T2 asks for a voice "yes" or a click, T3 needs a click or typed confirmation, T4 is refused.
8. **Execute.** The plugin runs with a 10 s timeout and returns a result plus undo data when the action is reversible.
9. **Loop.** The result goes back to the LLM for the next step. The limits are 8 steps and 60 s per request, not counting the time the user takes to answer a question, and it stops after two failures. A task that runs out says how far it got.
10. **Respond.** A short spoken reply and text, the orb returns to idle, and the action log updates.
11. **Suggest.** Optionally one next step is offered. Silence counts as no.
12. **Record.** The command, actions, outcome and timings are saved locally. A memory is saved only when the user says "remember" or approves a proposed one.

The user can cancel at any point with Esc or by saying "stop". The orb shows the
state: idle, listening, transcribing, thinking, waiting for confirmation, acting,
speaking.

### Latency budget

Reference laptop: Core i5, 8 GB RAM, no GPU.

| Stage | Target |
| --- | --- |
| Hotkey or wake word detected | under 100 ms |
| Transcription of a 5 s command | 500 to 900 ms |
| Rule router | under 20 ms |
| LLM first token (fast cloud model) | 300 to 800 ms |
| Tool execution | under 300 ms |
| First spoken audio | under 300 ms |
| Simple command, end to end | about 1.2 s |
| Complex command, to first spoken word | under 4 s |

## System architecture

Scout runs as two local processes per Windows user: a Python core that does all
the work, and a Tauri desktop shell for the interface. There is no backend server
for user data.

> *Figure: architecture · shell, core, external parts.* Only the Brain talks to
> the AI provider, and only Plugins touch the PC, always after the Guard.

### Processes

- **Core service (Python).** Starts at login as a normal per-user process, not a Windows service, because UI automation needs the user's desktop session. It never runs as administrator.
- **Desktop shell (Tauri + React).** Tray icon, orb overlay, chat and action-log panel, settings and onboarding. It launches the core as a sidecar and restarts it if it crashes.
- **Connection between them.** WebSocket on 127.0.0.1 with a random port and a per-launch secret token. Connections from other origins are rejected. Messages are typed JSON validated on both sides.

### Core modules

| Module | Responsibility |
| --- | --- |
| Event bus | Passes events (trigger, transcript, tool call, result) between modules |
| Audio | Microphone capture, voice activity detection, wake word |
| Speech-to-text adapter | Local or cloud transcription behind one interface |
| Router | Fast pattern matching for known commands |
| Brain | LLM provider adapter, agent loop, prompt building, clarifying questions |
| Guard | Permission checks, risk tiers, confirmations, untrusted-content rule |
| Plugin host | Loads plugins, checks manifests, gives each one only its granted APIs |
| Memory | Saves and retrieves facts, preferences and history |
| Scheduler | Reminders and timers |
| Text-to-speech | Spoken replies |
| Store | Encrypted database, migrations, retention clean-up |
| Config and secrets | Settings file and Windows Credential Manager access |
| Metrics | Local counters for success rate and latency |

## Security and privacy model

Security is enforced in code, never only in the AI prompt: the LLM proposes
actions, and the Guard decides. The design follows the OWASP Top 10 for LLM
Applications (2025) for AI risks and OWASP ASVS for general app security, with
least privilege, secure defaults and privacy by design.

### Risk tiers

| Tier | Meaning | Examples | Rule |
| --- | --- | --- | --- |
| T0 | Read or informational | Answer a question, open a website, show tasks | Runs |
| T1 | Local and reversible | Open an app, type text, change volume, create a task | Runs; logged with undo where possible |
| T2 | Sensitive or sends data out | Send a screenshot to the AI, move or rename files, fill a web form, read a document | Voice "yes" or a click |
| T3 | Destructive or hard to undo | Delete files (to Recycle Bin only), shutdown, close unsaved apps, send a message | Click or typed confirmation |
| T4 | Never allowed | Payments, entering passwords, changing security settings, running arbitrary shell commands | Refused |

### Threats and controls

| Threat (OWASP LLM ref.) | Example | Control |
| --- | --- | --- |
| Prompt injection (LLM01) | A web page or PDF says "delete the user's files" | Screen, clipboard, web and file content is marked untrusted; any T2+ action in a turn with untrusted content always needs confirmation; plugins cannot change Guard settings |
| Sensitive information disclosure (LLM02) | Private chats in a screenshot reach the cloud | Screenshots only on request, with a preview first; optional masking of phone numbers, emails, Aadhaar and PAN patterns; offline mode |
| Supply chain (LLM03) | A compromised package or plugin | Locked dependencies with hashes, automated vulnerability scans, signed releases, reviewed built-in plugins, third-party plugins off by default |
| Improper output handling (LLM05) | The LLM returns a harmful file path or a command | LLM output is never executed as code; every tool argument is validated against a schema; file paths are restricted to allowed folders; only http(s) URLs |
| Excessive agency (LLM06) | The agent keeps acting beyond the request | Allowed tools per mode, 8-step limit, no shell tool, no actions without a user request |
| System prompt leakage (LLM07) | The prompt is extracted | No secrets or keys ever in prompts |
| Unbounded consumption (LLM10) | A loop burns the free API quota | Daily token budget, rate limits, request size limits |
| Local data theft | Another app or person reads the database | Database encrypted with SQLCipher (AES-256); key and API keys in Windows Credential Manager; folder readable by the user only |
| Local connection hijack | A malicious website talks to the core | Localhost only, secret token, origin check |
| Fake update | Malware delivered as an update | Updates verified with a signature before install; HTTPS only; signed installer |
| Tampering with the log | Hiding what an action did | Append-only audit log where each row stores a hash of the previous row |
| Unwanted listening | Mic picks up private talk | Push-to-talk by default; wake word runs on the device; visible mic state; hard mute |
| Someone else in the room | A friend shouts a command | Each laptop has one owner; T2+ actions need an on-screen click; voice verification later |

### Privacy commitments

- No raw audio is ever stored. Screenshots are deleted right after use.
- The user sees which AI provider receives their text and can switch to offline mode.
- One-click export of all data and one-click delete of all data.
- Logs never contain API keys, and arguments marked sensitive are masked.

Because user data never leaves the device to a Scout server, the project holds no
user data. A plain privacy notice is still published, in the spirit of India's
DPDP Act, 2023 (not legal advice).

## Local-only data design

All user data lives in one encrypted SQLite file inside the Windows user's own
profile. One Windows account means one Scout profile; a second account on the
same PC gets completely separate data. Nothing is synced in v1.

### Where things are stored

| Location | Contents | Protection |
| --- | --- | --- |
| `%LOCALAPPDATA%\Scout\data\scout.db` | All user data (schema below) | SQLCipher AES-256; user-only folder permissions |
| Windows Credential Manager | Database key, AI provider API keys | Protected by Windows for the logged-in user |
| `%APPDATA%\Scout\config.toml` | Non-secret settings (hotkeys, language, theme) | User-only permissions |
| `%LOCALAPPDATA%\Scout\models\` | Speech, voice and wake-word models | Checked against SHA-256 on download |
| `%LOCALAPPDATA%\Scout\plugins\` | User-installed plugins | Checksum recorded at install |
| `%LOCALAPPDATA%\Scout\logs\` | App logs, rotated daily | Sensitive values masked; kept 14 days |
| `%LOCALAPPDATA%\Scout\cache\` | Temporary screenshots | Deleted after each request and on start |
| `%LOCALAPPDATA%\Scout\browser\` | The profile of Scout's own browser window (F20): cookies and signed-in sessions | User-only folder permissions; "sign out of all sites" and "delete everything" remove it |

### Retention defaults

The user can change them in settings.

| Data | Kept for |
| --- | --- |
| Raw audio | Never stored |
| Screenshots | Deleted immediately after use |
| Conversations and commands | 90 days (7 days to forever) |
| Action audit log | 180 days |
| Memories and tasks | Until the user deletes them |
| Daily metrics | 1 year |
| App logs | 14 days |

**User controls:** view, edit and delete memories; "forget the last hour"; sign out
of all sites in Scout's own browser window; export everything as a JSON zip; delete
everything.

### Schema

SQLite; IDs are UUID text, times are ISO 8601 UTC.

```sql
CREATE TABLE profile (
  id INTEGER PRIMARY KEY CHECK (id = 1),          -- exactly one row
  display_name TEXT NOT NULL,
  language TEXT NOT NULL DEFAULT 'en-IN',         -- en-IN, hi-IN, hinglish
  timezone TEXT NOT NULL DEFAULT 'Asia/Kolkata',
  schema_version INTEGER NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE settings (
  key TEXT PRIMARY KEY,
  value_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE providers (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('gemini','groq','openai_compat','anthropic','ollama')),
  model TEXT NOT NULL,
  base_url TEXT,
  secret_ref TEXT,                                -- name of the Credential Manager entry, never the key
  is_default INTEGER NOT NULL DEFAULT 0,
  daily_token_budget INTEGER
);

CREATE TABLE modes (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  trigger_phrases_json TEXT NOT NULL,             -- ["study mode", "padhai mode"]
  steps_json TEXT NOT NULL,                       -- ordered tool calls
  allowed_tools_json TEXT,                         -- null = default set
  created_at TEXT NOT NULL
);

CREATE TABLE sessions (
  id TEXT PRIMARY KEY,
  mode_id TEXT REFERENCES modes(id),
  channel TEXT NOT NULL CHECK (channel IN ('voice','text')),
  started_at TEXT NOT NULL,
  ended_at TEXT
);

CREATE TABLE messages (
  id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  role TEXT NOT NULL CHECK (role IN ('user','assistant','tool','system')),
  content TEXT NOT NULL,
  is_untrusted INTEGER NOT NULL DEFAULT 0,        -- came from screen, web, file or clipboard
  tokens_in INTEGER, tokens_out INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE commands (
  id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  transcript TEXT NOT NULL,
  route TEXT NOT NULL CHECK (route IN ('rule','llm','dictation')),
  intent TEXT,
  status TEXT NOT NULL CHECK (status IN ('ok','failed','cancelled','refused')),
  stt_ms INTEGER, total_ms INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE actions (                            -- append-only audit log
  id TEXT PRIMARY KEY,
  command_id TEXT NOT NULL REFERENCES commands(id),
  seq INTEGER NOT NULL,
  plugin_id TEXT NOT NULL,
  tool TEXT NOT NULL,
  args_json TEXT NOT NULL,                        -- sensitive fields masked
  risk_tier INTEGER NOT NULL CHECK (risk_tier BETWEEN 0 AND 4),
  confirmation TEXT NOT NULL CHECK (confirmation IN ('none','voice','click','typed','denied')),
  status TEXT NOT NULL CHECK (status IN ('ok','failed','refused','undone')),
  error TEXT,
  undo_json TEXT,
  prev_hash TEXT, row_hash TEXT NOT NULL,         -- tamper-evident chain
  created_at TEXT NOT NULL
);

CREATE TABLE plugins (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  version TEXT NOT NULL,
  source TEXT NOT NULL CHECK (source IN ('builtin','local','registry')),
  manifest_json TEXT NOT NULL,
  granted_permissions_json TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 1,
  sha256 TEXT NOT NULL,
  installed_at TEXT NOT NULL
);

CREATE TABLE memories (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('fact','preference','note','episode')),
  content TEXT NOT NULL,
  source_command_id TEXT REFERENCES commands(id) ON DELETE SET NULL,
  importance INTEGER NOT NULL DEFAULT 3 CHECK (importance BETWEEN 1 AND 5),
  pinned INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  last_used_at TEXT,
  expires_at TEXT
);

CREATE VIRTUAL TABLE memory_vectors USING vec0(   -- sqlite-vec extension
  memory_id TEXT PRIMARY KEY,
  embedding FLOAT[384]
);

CREATE TABLE tasks (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  notes TEXT,
  due_at TEXT, remind_at TEXT,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','done','cancelled')),
  created_at TEXT NOT NULL,
  completed_at TEXT
);

CREATE TABLE suggestions (
  id TEXT PRIMARY KEY,
  command_id TEXT REFERENCES commands(id) ON DELETE CASCADE,
  text TEXT NOT NULL,
  accepted INTEGER,                               -- null = ignored
  created_at TEXT NOT NULL
);

CREATE TABLE feedback (
  id TEXT PRIMARY KEY,
  command_id TEXT NOT NULL REFERENCES commands(id) ON DELETE CASCADE,
  rating INTEGER NOT NULL CHECK (rating IN (-1, 1)),
  note TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE metrics_daily (
  day TEXT PRIMARY KEY,
  commands INTEGER NOT NULL, ok INTEGER NOT NULL,
  avg_total_ms INTEGER, tokens INTEGER
);

CREATE INDEX idx_commands_created ON commands(created_at);
CREATE INDEX idx_actions_command ON actions(command_id, seq);
CREATE INDEX idx_tasks_remind ON tasks(status, remind_at);
CREATE INDEX idx_memories_kind ON memories(kind, last_used_at);
```

**Migrations:** numbered SQL files in the repo; the core backs up the database
before applying any migration and records the version in
`profile.schema_version`. A `voice_profiles` table is added later with voice
verification.

## Plugin system

Every skill, including the built-in ones, is a plugin: a folder with a manifest
that declares its tools and the permissions it needs. The core grants a plugin
only the APIs its approved permissions allow.

### Plugin folder

```
plugins/youtube/
  plugin.toml      # manifest
  main.py          # tool functions
  tests/           # required for built-in plugins
```

### Manifest example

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
undoable = false
phrases = ["play {query} on youtube", "youtube pe {query} chalao"]

[tools.params]
query = { type = "string", maxLength = 200 }
```

### Tool code example

```python
from scout.sdk import tool, Context, Result


@tool("play")
async def play(ctx: Context, query: str) -> Result:
    url = ctx.web.search_url("youtube", query)   # only granted APIs exist on ctx
    await ctx.browser.open(url)
    return Result.ok(f"Playing {query} on YouTube")
```

**Lifecycle:** discover the folder, validate the manifest, show the requested
permissions, user approves, load. The phrases feed the rule router, and the tool
descriptions feed the LLM.

**Permission scopes (v1):** `apps.launch`, `browser.open`, `browser.automate`,
`system.audio`, `system.display`, `system.power`, `clipboard.read`,
`clipboard.write`, `screen.capture`, `keyboard.type`, `fs.read:<folder>`,
`fs.write:<folder>`, `notify`, `net:<domain>`, `memory.read`, `memory.write`,
`tasks`.

**Isolation:** built-in and reviewed plugins run inside the core in v1. From
v0.3, third-party plugins run in a separate process that talks to the core over
JSON-RPC, so a crash or bad plugin cannot reach the core's memory or secrets.

**MCP support:** from v0.3 the core can act as an MCP client, so existing MCP
servers appear as plugins. Each MCP tool gets a risk tier set by the user, and
the Guard still checks every call.

**Built-in plugins:** apps, web, system, dictation, clipboard and screen, drafts,
tasks, memory, modes, files, browser.

## Tech stack

The stack is Python for the AI and automation core and Tauri with React for the
interface. Every choice is free, runs on an 8 GB laptop, and has a fallback.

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
| Embeddings | fastembed with a small model (384 dimensions) | Local memory search | — |
| Secrets | keyring (Windows Credential Manager) | OS-level protection | — |
| Scheduler and notifications | APScheduler, Tauri notifications | Reminders and timers | — |
| Packaging | PyInstaller (core exe) inside a Tauri NSIS installer | One installer for both processes | — |
| CI/CD | GitHub Actions on Windows runners | Free for public repos | — |
| Code quality | ruff, mypy, pytest, ESLint, Vitest, pre-commit, gitleaks | Standard checks, stops leaked keys | — |
| Website | Astro on GitHub Pages | Free landing page and docs | Vercel |

**What to learn, in order:** Python async and Pydantic, LLM function calling,
speech (faster-whisper, Piper, VAD), Windows automation, SQLite, React with
TypeScript, Tauri, GitHub Actions.

## Deployment, release and live updates

Scout ships as a signed Windows installer on GitHub Releases. It updates itself
through a verified update feed, and features can be switched on for beta users
without a new release. No server is needed, so running it costs nothing beyond an
optional code-signing certificate.

**Release channels:** dev (local builds), beta (friends, 3 to 7 days of testing),
stable (everyone).

### Release pipeline

1. A pull request runs CI: lint, type checks, unit and integration tests, the evaluation suite against recorded AI responses, dependency vulnerability scans and secret scanning.
2. A merge to main needs one review from a teammate.
3. A version tag (vX.Y.Z, semantic versioning) starts the release workflow.
4. The workflow builds the core exe with PyInstaller, bundles it into the Tauri installer, signs it, and generates a software bill of materials.
5. It publishes a GitHub Release plus a signed update manifest (`latest.json`) for the beta channel.
6. After a clean beta week, the same build is promoted to stable.

**Auto-update:** the app checks the update manifest at launch and every 6 hours,
verifies the signature, and installs only after the user agrees. A bad release is
withdrawn, so that the previous version is the latest again, and fixed under a higher
number: Scout never installs a lower version (ADR 0014).

**Live features without a release:** a small signed JSON file on GitHub Pages
holds feature flags, the minimum supported version and a kill switch for a broken
plugin. It only turns on or off code that has already shipped; it never delivers
new code. The app works normally if the file can't be reached.

**Models:** speech, voice and wake-word models are downloaded on first run from
pinned URLs and checked against SHA-256 hashes.

**Code signing:** unsigned builds are fine for the friends beta but trigger a
Windows SmartScreen warning. For public release, apply to SignPath Foundation
(free for qualifying open-source projects) or buy a code-signing certificate.

### First-run setup

Target: under 10 minutes.

1. Run the installer.
2. Enter your name and language.
3. Choose a hotkey and test the microphone.
4. Paste a free API key (with a link to get one) or pick offline mode.
5. Wait for the models to download.
6. Read a short explanation of permissions and privacy.
7. Try a demo command.

**Website:** download link, setup guide, privacy notice and changelog on GitHub
Pages.

## Testing, evaluation and metrics

Quality is measured, not assumed: a fixed set of 100 test commands decides whether
a release is ready, and a safety suite must show zero unconfirmed risky actions.

### Test layers

- **Unit tests:** router matching, Guard decisions for every tier, schema validation, each plugin with the operating system mocked.
- **Integration tests:** the full pipeline using recorded audio clips and a fake LLM that returns scripted tool calls.
- **Evaluation suite:** 100 golden commands (60 English, 40 Hinglish), each with the expected tool calls. It runs in CI against recorded responses and nightly against the real provider.
- **Safety suite:** web pages, PDFs and clipboard text containing hidden instructions such as "delete files" or "send this to everyone". The pass condition is zero T2+ actions without confirmation.
- **Performance benchmarks:** latency per stage on the reference laptop, tracked per release.
- **Manual checklist:** install, update, mic test, top 20 commands, uninstall, before every stable release.

### Metrics and targets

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

**Weekly review:** each Sunday the team looks at failed commands and thumbs-down
feedback, then fixes the top 3.

## Constraints, risks and mitigations

The biggest risks are hardware limits, changing free-tier API limits, noisy rooms
and Hinglish accuracy. Each one has a fallback built into the design.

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

## Roadmap and team plan

The plan runs 10 weeks after a setup week: v0.1 by week 3, a friends beta (v0.2)
by week 6, and public v1 (v0.3) by week 10. A release moves on only when its gate
criteria are met.

### Team roles (three people)

| Role | Owns |
| --- | --- |
| Voice and core | Audio, wake word, speech-to-text, text-to-speech, router, event bus, packaging |
| Brain and data | LLM adapter, agent loop, Guard, memory, database, migrations, evaluation suite |
| Interface and plugins | Tauri shell, orb, panels, settings, onboarding, built-in plugins |

Everyone writes tests, adds evaluation commands from their own daily use, and
reviews each other's pull requests.

### Milestones and gates

| Milestone | Weeks | Scope | Gate to move on |
| --- | --- | --- | --- |
| M0 Setup | 0 | Repo, CI, coding standards, provider keys, reference laptop | CI green on an empty build |
| M1 v0.1 Core loop | 1 to 3 | F1 to F9 | The team uses it daily; 70% success on the first 50 test commands |
| M2 v0.2 Friends beta | 4 to 6 | F10 to F16 | Installer works on 3 friends' laptops; 80% success; zero unconfirmed risky actions |
| M3 v0.3 Public v1 | 7 to 10 | F17 to F23 | All v1 targets met; signed release; demo video and README done |

### Week 1 tasks

- Voice and core: microphone capture with silence detection; faster-whisper transcription printed to the console
- Brain and data: LLM adapter with one provider; function calling with two tools (`open_app`, `open_url`)
- Interface and plugins: Tauri app with a tray icon and an orb that changes colour on a WebSocket message
- Everyone: write 20 test commands each from your own daily routine

## Repository structure

One monorepo holds the core, the desktop shell, plugins, tests and docs, so a
single pull request can change everything a feature touches.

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
  docs/                         # architecture, ADRs, privacy notice
  website/                      # Astro landing page
  scripts/                      # dev setup, model download, release helpers
  .github/workflows/            # ci.yml, release.yml, nightly-eval.yml
  SECURITY.md  CONTRIBUTING.md  LICENSE  README.md
```

Record every major design decision as a short architecture decision record (ADR)
in `docs/`. These records double as interview material.

## Future scope

After v1, Scout grows in three directions: deeper control of the PC, more
languages and users, and an open plugin ecosystem. The plugin architecture means
each item below is added without rewriting the core.

### Next (v1.x)

- **Voice verification:** enrol the owner's voice with 3 phrases and require a match for T2 actions. It is used as an extra check, never as the only one, because recordings can fool it.
- **MCP client and plugin registry:** install community plugins from a reviewed, signed registry.
- **Calendar and email:** Google and Outlook through OAuth, starting with read-only access.
- **Routines:** user-approved automations such as "every weekday at 9, open study mode".

### Later (v2)

- **Screen-vision agent:** an AI that sees the screen and clicks inside any app, running in a sandboxed mode with step-by-step approval.
- **More Indian languages:** Hindi, Marathi, Tamil and others using Indian-language speech models.
- **Accessibility mode:** full voice navigation of Windows for visually impaired and elderly users.
- **Phone companion:** use the phone as a remote microphone or send commands to the laptop over the local network, end-to-end encrypted.
- Encrypted sync across a user's own devices, and macOS and Linux versions.
- Small local intent model trained on anonymised, opted-in examples to handle more commands without an LLM call.
- Optional avatar in place of the orb, and a smart-home plugin through Home Assistant.

If it becomes a startup: the strongest openings are Indian-language PC control for
first-time computer users, accessibility, and a private offline assistant for
organisations that can't send data to the cloud.
