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
2. A step is one of two things: a **tool step**, which calls a loaded plugin's
   tool with arguments the user wrote, or a **timer step**, which is a number of
   minutes. Opening an app, opening a URL and setting the volume are all tool
   steps -- the three the design spec names are not special cases in the
   schema, they are what the shipped plugins happen to offer. Steps run in
   order. A timer writes a `tasks` row and fires against it, so a mode's
   fifty-minute study timer and a reminder are the same record; the scheduler
   takes over the firing in T2.16 and the row does not change.
   A step may be marked **optional**.
3. The trigger phrases go to the rule router, so "study mode" costs no model
   call.
4. `allowed_tools_json` is a ceiling, not a list of steps: while a mode is
   running, only the tools it names may be called, so a mode cannot be talked
   into doing more than it says.
5. Scout reports what it did: "study mode is on, all 4 steps." A step that
   fails is **named by its number and its label**, and the mode goes on only if
   that step was marked optional. A required step that fails ends the run
   there: the steps after it were written expecting it, and a coding mode
   whose editor did not open should not go on arranging windows around a
   window that is not there. An optional step is the author saying this one
   does not matter -- the music, the second browser -- so those are reported
   and skipped.
6. Ending a mode closes nothing. Scout opened the apps; the user owns them.
   What ending does take away is the ceiling, so `stop_mode` exists and is
   never itself blocked by a ceiling: a mode nobody can leave by voice would
   make Scout worse than no mode at all.
7. Four modes ship: **study**, **coding**, **focus** and **work**. They are rows
   seeded by a migration, not defaults in code, so deleting one deletes it for
   good rather than until the next start. None of them opens anything only its
   author could want -- no college portal, no playlist -- because a default
   that opens the wrong site is worse than one that opens nothing. Work came
   last (T2.42): the golden set had "start work mode" and "work mode shuru
   karo" in it from the beginning and both went to the brain, because the mode
   they name did not exist.
8. A mode can be started **for a while** (T3.29): "run focus mode for an hour". From
   one minute to ten hours, and the reply says when it ends, so that a wrong hour is
   heard at once. When the time is up the mode ends as `stop_mode` would: the ceiling
   goes and nothing is closed. The hour replaces the mode's own timer, or adds one, so
   one reminder says that the time is up. Starting a mode again, or another one,
   replaces the end. The end does not survive a restart, and neither does the mode;
   the reminder does.

## 5. Interfaces

| Direction | Message or tool | Notes |
| --- | --- | --- |
| ← | `modes.listed` | id, name, phrases, steps, allowed tools |
| → | `modes.saved` | Create or update. The core checks the name, the phrases, and every step (loaded, T0 or T1, filled in as declared, not a mode inside a mode). It answers with `modes.listed`, or an `error` naming the step |
| → | `modes.deleted` | id |
| Tool | `start_mode(name, minutes)` | Runs a mode, for `minutes` when given (§4.8). Tier 1; asks first in a turn that read something (ADR 0010) |
| Tool | `stop_mode()` | Leaves the active mode and its ceiling. Tier 1; asks first in a turn that read something |
| Tool | `list_modes()` | Names and phrases. Tier 0 |
| → | `mode.activate` | Starts a mode from the shell (T2.8) |
| ← | `mode.changed` | Which mode is active, and per step what it was and whether it worked |

`modes.saved` is a shell message, not a tool: a model that could write a mode could write itself
a mode that opens anything, and then call it.

## 6. Risk tier and Guard rules

`start_mode` is **T1 (reversible)** per the design spec's feature table. Each
step is also checked on its own, through the plugin host, at the tier its own
tool carries.

**No step may be above T1**, and a mode containing one is refused rather than
saved or run. A mode is a list the user wrote once and starts by voice: a T2
step inside it would stop halfway through and ask about something the user is
no longer looking at, and a T3 step would ask for a click in the middle of six
windows opening. This is narrower than "asks for that step", which is what an
earlier draft of this spec said, and it is narrower on purpose.

The running mode's `allowed_tools_json` narrows the Guard for the length of the
run. It is the first question the Guard asks and it only ever takes away: a
tool the user has not permitted stays refused whatever a mode says, a T4 on the
list is still refused, and a T3 on the list still needs its click. Two
consequences follow in code:

- The `modes` plugin's own tools are never covered by a ceiling (§4.6).
- Every step of a mode must be inside that mode's own list, checked before the
  mode is saved or started. A mode whose first step its own ceiling would
  refuse cannot run at all, and finding that out by running it is worse than
  refusing to save it.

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
- **AC2.** Given a mode whose third step fails and is marked optional, when it
  runs, then steps four and five still run and the reply names the failure;
  given the same step not marked optional, then the run ends at step three and
  the reply names its number and its label.
- **AC3.** Given a mode with a step above T1, when it is saved or started, then
  it is refused with that step named.
- **AC4.** Given a mode running, when a tool outside `allowed_tools_json` is
  called, then it is refused.
- **AC5.** Given a mode whose steps are not all inside its own
  `allowed_tools_json`, when the user saves it, then the save is refused with
  the step named.
- **AC6.** Given a mode the user deletes, when they say its phrase, then
  nothing runs and Scout says there is no such mode.
- **AC7.** Given twelve steps, when the mode runs, then it finishes inside the
  budget in §10 or reports which step is still going.
- **AC8.** Given a mode with an empty `allowed_tools_json`, when it is running,
  then `stop_mode` still works.
- **AC9.** Given a first run, then study, coding, focus and work exist, each
  with an English and a Hinglish trigger phrase, and each runs on the plugins
  that ship with Scout.
- **AC10.** Given "run focus mode for an hour", when the hour is up, then the mode
  ends, its ceiling is gone, nothing was closed, and one reminder says so. A mode that
  was stopped or started again in between is left alone.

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

- ~~The design spec does not say what happens when a mode is started while
  another is running.~~ Answered in T2.3: the second runs and its ceiling
  replaces the first's, because two ceilings at once has no obvious meaning.
- ~~Nothing says whether a timer step survives a restart.~~ Answered in T2.3:
  the `tasks` row survives and the countdown does not, so a timer running when
  Scout stops does not fire. F14's late-reminder rule (T2.15) is what makes it
  fire on the next start, against the row the mode already wrote.
- The step types in §4.2 are this spec's reading of "opening apps, sites and
  timers" plus the plugin tools that already exist. The design spec lists only
  those three.
- Whether a mode may be started by a plugin's tool is unanswered. Assumed: no,
  to keep one mode from starting another. Not enforced in code yet: nothing
  stops a step naming `modes.start_mode`, and T2.7's editor is where that
  belongs.
- The design spec's permission list has no scope for modes, and the plugin that
  starts them needs one. T2.3 added `modes` to `SCOPES` as Scout's own, rather
  than leaving a plugin to invent it. See F10 §12.
- The settings screen for creating and editing modes is not built. T2.3 shipped
  the table, the runner, the three defaults and the tools; `modes.listed`,
  `modes.saved` and `modes.deleted` are still unimplemented, which is why §6's
  "refuses to save" is enforced in `scout.modes.validate` rather than in an
  editor. Starting and stopping over IPC (`mode.activate`, T2.8) is done.
