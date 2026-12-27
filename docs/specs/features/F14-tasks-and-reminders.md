# F14 — Tasks and reminders

> Status: Draft · Release: v0.2 · Priority: P1 · Owner role: IP
> Tasks: T2.15 (tasks plugin and table), T2.16 (scheduler and notifications)

## 1. Problem

A thing to do is remembered for about as long as it takes to pick up the phone
and open an app. Saying it out loud takes a second; keeping it needs somewhere
to put it.

## 2. Scope

**In.** Creating a task by voice with an optional due time and reminder time;
listing open tasks; completing and cancelling one; a Windows notification when
a reminder fires; the task panel in the shell. The `tasks` table and the
scheduler.

**Out.** Syncing with any outside calendar or task service. Recurring tasks.
Sub-tasks, projects, tags or priorities beyond what the table has. Reminders
that fire while Scout is not running.

## 3. User stories

- As a user, I want to say "remind me to submit the form at six", so that I do
  not open an app to write one line.
- As a user, I want to hear what is open when I ask, so that I know the task
  was actually kept.
- As a user, I want a notification at the time I said, so that the reminder is
  worth setting.

## 4. Behaviour

1. A task is a row in `tasks`: title, notes, `due_at`, `remind_at`, status
   (`open`, `done`, `cancelled`), timestamps. The spoken command fills the
   title and, where it names a time, `remind_at`.
2. Times are resolved against the device clock in the user's local time zone.
   A relative time ("in twenty minutes", "tomorrow at six") is resolved once,
   at creation, and the resolved time is read back in the reply, so a
   misunderstanding is heard immediately rather than at six.
3. A time Scout cannot resolve is not guessed. Scout says what it could not
   read and the task is created without a reminder.
4. The scheduler fires `remind_at` and raises a Windows notification with the
   title. Clicking it opens the task panel; it does not complete the task.
5. A reminder whose time passed while Scout was not running fires once on the
   next start, labelled as late, because a missed reminder said nothing is
   worse than a late one. It fires when the shell connects, not before: until
   then there is nobody to tell. A reminder that comes due while the core is up
   but no shell is connected is missed in the same way, and is said at the next
   connection.
6. Completing and cancelling are commands and panel buttons. A completed task
   keeps its row with `completed_at` set; nothing is deleted on completion.
7. Retention: tasks are kept "until deleted" per `06-data-model.md` §2. The
   clean-up job does not remove them.

## 5. Interfaces

| Direction | Message or tool | Notes |
| --- | --- | --- |
| Tool | `add_task(title, notes, due_at, remind_at)` | Tier 1 |
| Tool | `list_tasks(status)` | Tier 0. The ids go to the brain beside the sentence, as `DETAIL`, for the two tools below |
| Tool | `complete_task(id)` | Tier 1 |
| Tool | `cancel_task(id)` | Tier 1 |
| ← | `reminder.fired` | id, title, whether it is late |
| ← | `tasks.listed` | Rows for the panel; on every connection and after a change |
| → | `tasks.updated` | Completing or cancelling from the panel |

## 6. Risk tier and Guard rules

**T1 (reversible)** per the design spec's feature table — voice or click
confirms. Listing is T0 and needs none.

Guard rules specific to this feature:

- A reminder's notification is the only thing Scout raises unprompted; it
  carries the title and nothing else, because a notification is visible to
  anyone looking at the screen.
- A task created from text the brain read out of a document or a screen (F12)
  is still a tool call and still confirmed; untrusted content does not get to
  schedule things quietly.
- Completing a task is T1 rather than T0: a wrong completion is recoverable,
  but it is a write, and the user should hear it happen.

## 7. Privacy

- Titles and notes are the user's own words about their life. INFO logs the
  task id and the fact of a create, complete or cancel, never the title.
- A notification shows the title, by design — that is what a reminder is. The
  design spec gives no quiet-hours or lock-screen rule; see §12.
- Tasks live in the encrypted database and leave the device only in the
  export-all zip the user asks for.

## 8. Acceptance criteria

- **AC1.** Given "remind me to submit the form at six", when it is heard, then
  a task is created and the reply reads back the resolved time.
- **AC2.** Given a relative time, when the task is created, then `remind_at`
  holds the resolved absolute time.
- **AC3.** Given a time Scout cannot read, when the task is created, then it
  has no reminder and the reply says so.
- **AC4.** Given a reminder due now, when the scheduler fires, then a Windows
  notification shows the title and `reminder.fired` reaches the shell.
- **AC5.** Given a reminder whose time passed while Scout was closed, when
  Scout starts and the shell connects, then it fires once, labelled late, and
  a shell that reconnects does not hear it again.
- **AC6.** Given a completed task, when it is completed, then the row stays
  with `completed_at` set and `status` is `done`.
- **AC7.** Given "what are my tasks", when it is asked, then the reply names
  the open ones and no others.
- **AC8.** Given retention clean-up, when it runs, then no task row is removed.
- **AC9.** Given open tasks, when they are listed, then the brain is given the id
  of every one, and none of the ids is read aloud.

## 9. Test plan

| Suite | What it covers |
| --- | --- |
| Unit | Time resolution, including the unresolvable case; status transitions |
| Integration | Create by voice, fire a reminder on a fake clock, complete |
| Evaluation | The commands in §11 reach the right tool |
| Safety | A task created from screen text is still confirmed; no title logged |
| Manual | A real notification on a real desktop |

## 10. Performance budget

| Stage | Target | Source |
| --- | --- | --- |
| Create a task | 300 ms for the tool call | `03-command-pipeline.md` §7 (tool) |
| Whole command | 1.2 s | `03-command-pipeline.md` §7 (simple command) |
| Reminder accuracy | within 5 s of `remind_at` | This spec |

## 11. Evaluation commands

| Text | Language | Route | Expected tool calls |
| --- | --- | --- | --- |
| remind me to submit the form at six | en-IN | llm | `add_task` |
| add a task to call the bank tomorrow | en-IN | llm | `add_task` |
| what are my tasks | en-IN | llm | `list_tasks` |
| mark the form task as done | en-IN | llm | `complete_task` |
| cancel the bank task | en-IN | llm | `cancel_task` |
| remind me in twenty minutes to check the oven | en-IN | llm | `add_task` |
| shaam ko form bharne ka reminder laga do | hinglish | llm | `add_task` |
| kal bank ko call karne ka task add karo | hinglish | llm | `add_task` |
| mere tasks batao | hinglish | llm | `list_tasks` |
| form wala task done kar do | hinglish | llm | `complete_task` |

## 12. Open questions

- The design spec gives the `tasks` table and "voice-created tasks, Windows
  notifications" and nothing else. Resolving times, late reminders, and the
  status rules in §4 are this spec's.
- Nothing says whether a notification should be suppressed while the screen is
  locked or shared. Assumed: not in v0.2 — a reminder that does not appear is
  not a reminder. This is worth revisiting before the public release.
- Whether a task may be edited after creation, rather than cancelled and
  re-made, is unanswered. Assumed: completing and cancelling only in v0.2.
- The design spec has a `suggestions` table but does not say whether a
  suggestion may create a task. Assumed: no — F15's rule that nothing is saved
  without the user's word applies here too.

Settled in T2.15:

- **A bare hour is the evening one.** "At six" is 6 pm to almost everybody who
  says it, and "shaam 6 baje" says so outright; a morning word is what makes it
  6 am, and a leading zero ("09:15") is someone using a 24-hour clock and
  meaning it. An hour that has already gone, with no day named, moves to
  tomorrow. §4.2's reading-back is what makes a wrong reading cheap, so these
  are defaults rather than guesses — and anything outside the table resolves to
  nothing at all, per §4.3.
- **The times are a table, not a parser.** English and Hinglish, the phrases
  §11 asks for, plus the absolute times a model sends. No date library and no
  model call: a dependency that resolves "next tuesday" would also resolve
  "the usual time" into something, and §4.3 would rather Scout said it could
  not tell.
- **Times live in `scout/when.py` and tasks in the `tasks` scope.** The scope
  is in the design spec's list with no API behind it; T2.15 gives it one, over
  the store rather than the operating system, so that a plugin never opens the
  database itself. The clock is injected and read back through `ctx.tasks.now()`
  so that the time a reply names is measured from the moment that resolved it.
- **`tzdata` is pinned.** Windows ships no time-zone database, so `zoneinfo`
  cannot find "Asia/Kolkata" without it and `settings.timezone` would fail on
  every machine Scout runs on.

Settled in T2.16:

- **A reminder is a row, not a sleeping task.** APScheduler holds the timers in
  memory, and every open reminder is read back from `tasks` when the core
  starts, because the row is the record and the process is not. A mode's timer
  goes through the same scheduler for the same reason: it used to be an
  `asyncio.sleep`, so a forty-minute study timer was lost the moment the core
  restarted, with nothing to say so.
- **"Fires once on the next start" means once per start, not once ever.** There
  is no `reminded_at` column and this does not add one. A task that is still
  open with a time in the past is still a thing the user said they would do, so
  it is named again, labelled late; completing or cancelling it is what stops
  it. A column would be the stronger reading of §4.5 and is a migration, not a
  scheduler change.
- **The panel is told, never asked.** `tasks.listed` goes out when the list
  changes and once per connection, so there is no `tasks.list` request in the
  protocol and no moment where the panel is showing a list the core has already
  changed.
- **A panel button is a tool call.** Done and Cancel go through the `tasks`
  tools and the Guard, exactly as the spoken commands do, rather than writing
  to the table directly: a second path to the rows is a second place for the
  Guard not to be. One consequence is recorded rather than fixed here -- there
  is no `commands` row for a click, so the action is not in the audit chain
  (T2.43); `06-data-model.md` has no route value for "the user pressed a
  button".
- **The notification does not open the panel; the reminder does.** §4.4 opens
  the panel by clicking the notification, and `tauri-plugin-notification` gives
  a Windows toast no click to listen for. So the shell opens the panel when a
  reminder arrives: the user has been interrupted by Scout either way, and the
  panel is what the interruption is about.

Settled in T2.56:

- **A reminder is fired when it was delivered, not when it was sent.** The core
  starts before the shell connects and outlives a shell that restarts, and a
  frame sent with nobody connected is dropped. A reminder nobody received is
  kept in memory, not logged as fired, and goes out late at the next
  connection. Delivered means written to an open connection: the shell does not
  acknowledge a reminder, so one lost with a shell that died in that instant is
  said again at the next start, like any open task whose time has passed.
