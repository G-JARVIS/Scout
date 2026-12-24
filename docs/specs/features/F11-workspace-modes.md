# F11 — Workspace modes

> Status: Draft · Release: v0.2 · Priority: P0 · Owner role: IP
> Tasks: T2.7 (plugin and table), T2.8 (activation over IPC), T2.9 (timers through the scheduler)

## 1. Problem

Starting work means the same six actions every time: open the editor, open the
docs, open the tracker, mute the speakers, start a timer. Each is one command
to Scout and five more to remember.

## 2. Scope

**In.** Creating, editing, deleting and running modes. The five step types
above. Trigger phrases. The settings screen.

**Out.** Closing apps or restoring the previous state — Scout does not take
windows away. Automatic modes by time of day or calendar, which belong with
F16's briefing and suggestions. Sharing a mode with another user. Nested modes.

## 3. User stories

- As a user, I want to say "study mode" and have my six things open, so that I
  start working instead of arranging windows.
- As a user, I want to edit the steps later, so that a mode keeps up with how I
  actually work.
- As a user, I want a mode that cannot do more than it lists, so that I can
  make one without thinking about it again.

## 4. Behaviour

A **mode** is a named list of steps the user defines once and starts by voice.

1. Modes are rows in the `modes` table: name, trigger phrases, steps, allowed
   tools. The user creates and edits them in settings; Scout does not invent a
   mode from watching.
2. A step is one of: open an app, open a URL, start a timer, set the volume,
   or call a tool a loaded plugin provides. Steps run in order. Timers go
   through the scheduler F14 uses, so a mode's fifty-minute study timer and a
   reminder are the same mechanism (T2.9).
3. The trigger phrases go to the rule router, so "study mode" costs no model
   call.
4. `allowed_tools_json` is a ceiling, not a list of steps: while a mode is
   running, only the tools it names may be called, so a mode cannot be talked
   into doing more than it says.
5. Scout reports what it did: "Study mode: opened three apps and a timer." A
   step that fails is named and the rest still run, because a browser that did
   not open is no reason to leave the editor closed.
6. Ending a mode closes nothing. Scout opened the apps; the user owns them.

## 5. Interfaces

| Direction | Message or tool | Notes |
| --- | --- | --- |
| ← | `modes.listed` | id, name, phrases, steps, allowed tools |
| → | `modes.saved` | Create or update; the core validates and replies |
| → | `modes.deleted` | id |
| Tool | `start_mode(name)` | Runs a mode. Tier 1 |
| Tool | `list_modes()` | Names and phrases. Tier 0 |
| → | `mode.activate` | Starts a mode from the shell (T2.8) |
| ← | `mode.changed` | Which mode is active, and per step what it was and whether it worked |

`modes.saved` is a shell message, not a tool: a model that could write a mode could write itself
a mode that opens anything, and then call it.

## 6. Risk tier and Guard rules

`start_mode` is **T1 (reversible)** per the design spec's feature table —
confirmed by voice or click. Each step is also checked on its own at the tier
its own tool carries, so a mode containing a T2 step asks for that step. A mode
may not contain a T3 or T4 step; the editor refuses to save one.

The running mode's `allowed_tools_json` narrows the Guard for the length of the
run. It never widens it: a tool the user has not permitted stays refused
whatever a mode says.

## 7. Privacy

- Modes are rows in the encrypted database. INFO logs the mode name and the
  step count, not the URLs.
- A mode's URLs are the user's browsing, so `modes.listed` is sent only to the
  settings screen on the authenticated socket, like every other frame.
- Deleting a mode deletes its row. Past runs stay in the audit log.

## 8. Acceptance criteria

- **AC1.** Given a mode with five steps, when the user says its trigger phrase,
  then the rule router matches it without a model call and all five run in
  order.
- **AC2.** Given a mode whose third step fails, when it runs, then steps four
  and five still run and the reply names the failure.
- **AC3.** Given a mode, when it starts, then the Guard asks once for the mode
  (T1) and again for any step above T1.
- **AC4.** Given a mode running, when a tool outside `allowed_tools_json` is
  called, then it is refused.
- **AC5.** Given a step that would be T3, when the user saves the mode, then
  the save is refused with the step named.
- **AC6.** Given a mode the user deletes, when they say its phrase, then
  nothing runs and Scout says there is no such mode.
- **AC7.** Given twelve steps, when the mode runs, then it finishes inside the
  budget in §10 or reports which step is still going.

## 9. Test plan

| Suite | What it covers |
| --- | --- |
| Unit | Step validation; tier ceiling; phrase registration |
| Integration | A whole mode over fake OS backends, one step failing |
| Evaluation | The trigger phrases in §11 route to `start_mode` |
| Safety | A T3 step cannot be saved; `allowed_tools_json` is a ceiling |
| Manual | Six real apps on a real desktop |

## 10. Performance budget

| Stage | Target | Source |
| --- | --- | --- |
| Route a trigger phrase | 20 ms | `03-command-pipeline.md` §7 (rule route) |
| First step started | 1.2 s from the end of speech | `03-command-pipeline.md` §7 (simple command) |
| Six steps finished | under 6 s | This spec, 1 s a step |

## 11. Evaluation commands

| Text | Language | Route | Expected tool calls |
| --- | --- | --- | --- |
| study mode | en-IN | rule | `start_mode` |
| start work mode | en-IN | rule | `start_mode` |
| what modes do i have | en-IN | llm | `list_modes` |
| set up my gaming mode | en-IN | llm | none, settings only |
| run focus mode for an hour | en-IN | llm | `start_mode` |
| study mode chalu karo | hinglish | rule | `start_mode` |
| work mode shuru karo | hinglish | rule | `start_mode` |
| mere modes batao | hinglish | llm | `list_modes` |
| focus mode lagao | hinglish | rule | `start_mode` |
| naya mode banao | hinglish | llm | none, settings only |

## 12. Open questions

- The design spec does not say what happens when a mode is started while
  another is running. Assumed: the second runs and its allowed-tool ceiling
  replaces the first's, because two ceilings at once has no obvious meaning.
- Nothing says whether a timer step survives a restart. Assumed: no in v0.2 —
  timers are in memory; F14's reminders are the durable ones.
- The step types in §2.2 are this spec's reading of "opening apps, sites and
  timers" plus the plugin tools that already exist. The design spec lists only
  those three.
- Whether a mode may be started by a plugin's tool is unanswered. Assumed: no,
  to keep one mode from starting another.
