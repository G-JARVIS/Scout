# 00 — Product

Derived from `docs/design/scout-design-spec.md` (Overview; Personality and wake
word; Users and daily use cases; Roadmap and team plan; Future scope).

## 1. What Scout is

Scout is a voice-first desktop assistant for Windows. It turns spoken English or
Hinglish into real actions on the user's laptop and keeps all personal data on
that laptop only.

Version 1 serves the builders and a few friends — 3 to 10 daily users — and
doubles as a portfolio project.

## 2. Goals for v1

| # | Goal | Measure |
| --- | --- | --- |
| G1 | Useful daily | Each user runs 20+ commands a day by week 8 |
| G2 | Fast | Simple commands finish in about 1.2 s; complex ones start speaking within 4 s |
| G3 | Safe | No risky or irreversible action without explicit confirmation; every action logged |
| G4 | Private | Data stored locally and encrypted; only the text a request needs leaves the device, and only to the provider the user picked |
| G5 | Extensible | A new skill is one plugin folder, with no change to the core |
| G6 | Shippable | Signed installer, auto-update, setup in under 10 minutes |

Targets are tracked in `07-quality.md`.

## 3. Out of scope for v1

- Cloud accounts, sync, or any server that stores user data.
- Payments, banking, or typing passwords on the user's behalf.
- A background agent that acts without being asked.
- macOS and Linux — after Windows is stable.
- Training custom AI models.

## 4. Key product decisions

| Decision | Choice | Reason | ADR |
| --- | --- | --- | --- |
| Platform | Windows 10/11 first | Most of the target group uses it | — |
| User data | Encrypted SQLite on the device, one profile per Windows user | Privacy, zero server cost | [0002](../adr/0002-local-encrypted-sqlite.md) |
| AI models | User brings their own API key; provider switchable; offline mode via Ollama | Free tiers, no billing system needed | [0003](../adr/0003-bring-your-own-key-llm-adapter.md) |
| Trust | Risk-tiered permissions, confirmations and an audit log | Prevents unwanted actions (OWASP "excessive agency") | [0004](../adr/0004-guard-with-risk-tiers.md) |
| Extensibility | Plugin folders with a permission manifest | Friends add skills without touching the core | [0005](../adr/0005-plugin-manifests-with-permissions.md) |

## 5. Personality

Scout is a curious, loyal engineer friend: upbeat, brief, and always reports back
what it did. **Personality shapes only wording and voice; it never overrides the
Guard.**

| Trait | How it shows |
| --- | --- |
| Brief | Replies in one or two sentences unless asked for more: "Done, Chrome is open." |
| Upbeat, not cheesy | Light humour when things go well; plain and clear when something fails |
| Curious helper | Asks one clarifying question when unsure; offers at most one next step |
| Honest | Says when it can't do something or isn't sure; never claims an action worked when it didn't |
| Bilingual | Answers in the language the user spoke, English or Hinglish |

Personality settings: voice, reply length (short or normal), humour on or off,
reply language.

## 6. Wake word

- Default: "Hey Scout", a custom openWakeWord model.
- Each user can change it in settings: pick a bundled model (openWakeWord ships a
  pretrained "Hey Jarvis"), train their own, or turn the wake word off and use
  push-to-talk only.
- Stored per user in the `settings` table under key `wake_word`.
- Names of fictional characters are used only as personal wake words, never in
  public branding.

## 7. Naming

Several existing AI products already use the name Scout. It is fine for v1 and
the portfolio. Before any public launch: check GitHub, domain and trademark
availability, and consider a distinctive full name (for example, ScoutDesk).

## 8. Users

| User | Typical day | Most valuable features |
| --- | --- | --- |
| Student | Classes, assignments, notes, college portal, messages | Talk-to-type, study mode, reminders, drafts |
| Developer | VS Code, GitHub, docs, debugging | Explain errors, coding mode, quick search |
| Group member | Coordinates with friends, shares tips | Shared plugins, workspace modes |

All users are on their own laptops. Each laptop has one owner.

## 9. A typical day

| When | User says or does | What Scout does | Feature |
| --- | --- | --- | --- |
| Laptop starts | Logs in | Greets by name, reads open tasks and today's reminders | F16 Startup briefing |
| Study time | "Study mode" | Opens notes, the college portal and focus music, starts a 50-minute timer | F11 Workspace modes |
| Coding | "Explain this error" | Reads the clipboard (or a screenshot after a preview), explains and suggests a fix | F12 Explain screen |
| Messaging | Holds the hotkey and speaks Hinglish | Types a cleaned-up message into the open chat window | F5 Talk-to-type |
| Admin work | "Write a leave mail to my professor for Friday" | Drafts the email and opens it for review; the user sends it | F13 Drafts |
| Quick tasks | "Volume 30", "open LeetCode", "lock" | Runs instantly, no AI call | Rule router |
| Recall | "What did I work on yesterday?" | Summarises yesterday's commands and notes | F15 Memory |
| Planning | "Remind me to submit the DBMS assignment at 6" | Saves a task and shows a Windows notification at 6 pm | F14 Tasks and reminders |
| After a task | Opens the assignment file | Offers one next step: "Start a focus timer?" | F21 Suggestions |

## 10. Roadmap

Ten weeks after a setup week. A release moves on only when its gate is met.

| Milestone | Weeks | Scope | Gate to move on |
| --- | --- | --- | --- |
| M0 Setup | 0 | Repo, CI, coding standards, provider keys, reference laptop | CI green on an empty build |
| M1 v0.1 Core loop | 1 to 3 | F1 to F9 | The team uses it daily; 70% success on the first 50 test commands |
| M2 v0.2 Friends beta | 4 to 6 | F10 to F16 | Installer works on 3 friends' laptops; 80% success; zero unconfirmed risky actions |
| M3 v0.3 Public v1 | 7 to 10 | F17 to F23 | All v1 targets met; signed release; demo video and README done |

## 11. Team roles

| Role | Owns |
| --- | --- |
| Voice and core | Audio, wake word, speech-to-text, text-to-speech, router, event bus, packaging |
| Brain and data | LLM adapter, agent loop, Guard, memory, database, migrations, evaluation suite |
| Interface and plugins | Tauri shell, orb, panels, settings, onboarding, built-in plugins |

Everyone writes tests, adds evaluation commands from their own daily use, and
reviews each other's pull requests.

### Week 1 tasks

- Voice and core: microphone capture with silence detection; faster-whisper transcription printed to the console.
- Brain and data: LLM adapter with one provider; function calling with two tools (`open_app`, `open_url`).
- Interface and plugins: Tauri app with a tray icon and an orb that changes colour on a WebSocket message.
- Everyone: write 20 test commands each from your own daily routine.

## 12. Future scope

Not built in v1. Listed so no v1 decision blocks them.

**Next (v1.x)** — voice verification (3 enrolment phrases, required for T2
actions, always as an extra check because recordings can fool it); MCP client and
a reviewed, signed plugin registry; calendar and email through OAuth, read-only
first; user-approved routines such as "every weekday at 9, open study mode".

**Later (v2)** — screen-vision agent in a sandboxed mode with step-by-step
approval; more Indian languages (Hindi, Marathi, Tamil); accessibility mode for
full voice navigation of Windows; phone companion as a remote microphone over the
local network, end-to-end encrypted; encrypted sync across a user's own devices;
macOS and Linux; a small local intent model trained on anonymised, opted-in
examples; an optional avatar in place of the orb; a smart-home plugin through
Home Assistant.

**If it becomes a startup** — the strongest openings are Indian-language PC
control for first-time computer users, accessibility, and a private offline
assistant for organisations that can't send data to the cloud.

## Open questions

- Nothing in the design spec defines how a "group member" shares a plugin with friends in v1, given that there is no registry until v1.x. Copy the folder by hand?
- The three user types are described but there is no stated primary user for conflicting priorities. Who wins when the student and developer needs disagree?
- "Greets by name, reads open tasks" at startup — is the briefing spoken aloud by default, or shown silently? The spec does not say.
- No success criterion is given for the portfolio goal (what "good portfolio project" means at review time).
- Humour on or off is a setting, but no rule says what Scout does when a command fails and humour is on. (Trait table says "plain and clear when something fails" — is humour suppressed entirely on failure?)
