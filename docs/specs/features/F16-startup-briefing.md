# F16 — Startup briefing

> Status: Draft · Release: v0.2 · Priority: P1 · Owner role: IP
> Tasks: T2.21 (greeting, open tasks, today's reminders)

## 1. Problem

Scout starts silently, so the tasks and reminders the user left yesterday only
exist if they think to ask. The one moment they are certainly looking at the
machine is the moment it starts.

## 2. Scope

**In.** A short briefing when Scout starts: a greeting, the open tasks, and
today's reminders. Where it is shown and spoken, and how the user turns it off.

**Out.** Weather, news, mail, calendar — anything from outside the device.
Suggestions and anything using the `suggestions` table. A briefing at any time
other than start. Reading out a task list longer than §4 allows.

## 3. User stories

- As a user, I want to hear what is waiting when Scout starts, so that
  yesterday's reminders are not lost.
- As a user, I want it short, so that it is not something I learn to sit
  through.
- As a user, I want to turn it off, so that a machine I restart ten times a day
  does not greet me ten times.

## 4. Behaviour

1. The briefing fires once, when the core is ready and the shell is connected —
   not on a reconnect, so a shell restart does not repeat it.
2. It reads, in this order: a greeting with the user's name if a memory holds
   one; the count of open tasks and the titles of at most three, soonest due
   first; today's reminders with their times.
3. With nothing to report it says one line ("nothing due today") rather than
   nothing at all, so the user can tell it is working.
4. It is spoken and shown. Speech obeys the F4 mute: a muted Scout shows it and
   stays quiet.
5. Any key, click or command stops the speech at once. A briefing that cannot
   be interrupted is an obstacle.
6. Settings: on, off, or silent (shown but not spoken). The design spec gives
   no default; §12 records the choice.
7. It calls `list_tasks` and reads memory; it takes no action and asks for no
   confirmation, because nothing in it is an action.

## 5. Interfaces

| Direction | Message or tool | Notes |
| --- | --- | --- |
| ← | `briefing.ready` | The lines, in order, with their kinds |
| → | `briefing.dismissed` | Stops the speech |
| Tool | `list_tasks(status)` | F14's, reused |
| Tool | `recall(query)` | F15's, for the name |

No tool triggers a briefing: it is a start-up event, and a tool that could
speak unprompted is a tool that can interrupt.

## 6. Risk tier and Guard rules

**T0 (read)** per the design spec's feature table. It reads two tables and
speaks; there is nothing to confirm.

Guard rules specific to this feature:

- The briefing never performs an action, whatever a task's title says. A task
  called "open my bank and transfer the fees" is read out as a title and
  nothing more.
- It is spoken on start and at no other time, so it cannot be used to make
  Scout talk at a chosen moment.

## 7. Privacy

- The briefing speaks task titles aloud at start-up, which may be in a room
  with other people. The silent setting exists for that, and §12 records that
  the design spec gives no rule about it.
- INFO logs that a briefing was sent and how many lines; never the titles.
- Nothing leaves the device: every line comes from the local database.

## 8. Acceptance criteria

- **AC1.** Given two open tasks and one reminder today, when Scout starts, then
  the briefing names the count, at most three titles, and the reminder's time.
- **AC2.** Given nothing due, when Scout starts, then it says one line saying
  so.
- **AC3.** Given the shell reconnecting, when it reconnects, then the briefing
  is not repeated.
- **AC4.** Given a muted Scout, when it starts, then the briefing is shown and
  not spoken.
- **AC5.** Given the briefing speaking, when the user clicks or speaks, then it
  stops at once.
- **AC6.** Given the setting is off, when Scout starts, then nothing is shown
  or spoken.
- **AC7.** Given a task titled like a command, when the briefing reads it, then
  no tool is called.

## 9. Test plan

| Suite | What it covers |
| --- | --- |
| Unit | Line order; the three-title cap; the empty case; the settings |
| Integration | Start with seeded tasks and reminders, over a fake speaker |
| Evaluation | Not a command; covered by the integration test instead |
| Safety | A task title is never executed; the briefing fires only on start |
| Manual | A real start on a real desktop, with speech |

## 10. Performance budget

| Stage | Target | Source |
| --- | --- | --- |
| Briefing ready after the shell connects | under 500 ms | This spec |
| First audio | 300 ms | `03-command-pipeline.md` §7 |
| Whole briefing, spoken | under 15 s | This spec |

## 11. Evaluation commands

The briefing is not a command: it fires on start, so there is nothing for the
golden set to say. The commands below are the ones users say *about* it, and
they are the feature's evaluation rows.

| Text | Language | Route | Expected tool calls |
| --- | --- | --- | --- |
| what is on today | en-IN | llm | `list_tasks` |
| give me the briefing again | en-IN | llm | `list_tasks` |
| stop the briefing | en-IN | rule | none, the shell stops it |
| aaj kya hai | hinglish | llm | `list_tasks` |
| briefing band karo | hinglish | rule | none, the shell stops it |

## 12. Open questions

- The design spec does not give a default for the setting. Assumed: **on and
  spoken**, because a P1 feature that is off by default is not shipped. This is
  the first thing to change if the beta finds it irritating.
- Nothing says what the greeting should be, or whether it varies with the time
  of day. Assumed: a plain greeting, with the name only when a memory holds
  one.
- Whether a late reminder (F14 §4.5) fires inside the briefing or as its own
  notification is unanswered. Assumed: as its own notification, so a reminder
  is never only a line in a briefing the user talked over.
- The design spec lists a `suggestions` table beside this feature but never
  says what fills it. It is out of scope here and needs its own spec.
