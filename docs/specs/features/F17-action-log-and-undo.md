# F17 — Action log and undo

> Status: Draft · Release: v0.3 · Priority: P0 · Owner role: IP
> Tasks: T3.1 (hash chain, done), T3.2 (the panel), T3.3 (undo)

## 1. Problem

Scout did something a minute ago and the user is not sure what. The record
exists -- every action is a row in `actions` -- but the only way to read it is a
terminal, and the only way to take an action back is to work out the opposite
command.

## 2. Scope

**In.** A panel that lists every action, newest first, with what it was, its
risk tier, how it was confirmed and how it ended. Filtering that list. Actions
appearing while they run. Undo for an action that left undo data: a volume or
brightness change put back, a moved or renamed file returned (F19), a closed app
opened again once a tool closes apps (§12). A button that checks the log has not
been altered.

**Out.** Editing or deleting a row: the log is append-only (`06-data-model.md`
§6). Undoing several actions at once, and redo. Reading what was said, which is
the `commands` table and not this one. Export, which is a privacy control (F18).
Undo for tools that keep no undo data today.

## 3. User stories

- As a user, I want to see everything Scout did, so that I can trust it while I
  am not watching.
- As a user, I want to see what was refused and what I said no to, so that I know
  the Guard is working.
- As a user, I want to take back the last volume change or file move with a
  click, so that a misheard command costs nothing.

## 4. Behaviour

1. The panel opens from the tray, like the plugins and memory panels. It asks for
   the newest 50 rows with `query` (`resource: "actions"`) and for the next page
   with the cursor it was given.
2. Each row shows the time in the user's zone, the plugin and tool, the masked
   arguments, the tier, the confirmation (`none`, `voice`, `click`, `typed`,
   `denied`) and the outcome (`ok`, `failed`, `refused`, `undone`). A failed row
   shows its error. The row a disclosure writes (F12 §6) is listed like any
   other: sending something off the device is a thing Scout did.
3. Filters are the outcome, the plugin and the day. The core applies them; the
   shell never holds the whole log in order to search it.
4. While a command runs, `action.started` adds a row and `action.finished`
   settles it, so the list is live. **The core sends neither today**, though both
   are in the protocol, and the row's id is made when the row is written, after
   the tool has run. T3.2 has to make the id first.
5. **Undo is offered on a row that is `ok`, holds undo data and has not been
   undone.** What a tool stores as undo data is a set of arguments for the *same*
   tool: `set_volume` keeps `{"percent": 40}`, and undoing it is calling
   `set_volume` with 40. Undo is therefore an ordinary tool call.
6. A click on Undo sends `action.undo`. The core reads the row, checks that it
   may be undone, and makes the call through the plugin host and the Guard as a
   turn of its own on the `panel` route (T2.43).
7. The undoing call appends a row. The row it undoes is never changed
   (`06-data-model.md` §6). How the two are linked is open (§12).
8. An undo that no longer fits says so and changes nothing: the plugin is gone or
   turned off, or the tool reports that the thing it would put back has moved.
9. **A Verify button checks the chain** (`verify_chain`) and shows the answer: how
   many rows were checked and that they add up, or the first row that does not and
   what is wrong with it. A problem with the log as a whole, such as a missing end
   (ADR 0012), is said in words, since it has no row. Scout goes on working and
   goes on recording: stopping would let whoever altered the log also stop Scout.

## 5. Interfaces

| Direction | Message or tool | Notes |
| --- | --- | --- |
| → | `query` | `resource: "actions"`; filter by `status`, `plugin_id`, `day`. The frame is in the protocol; the core does not answer it yet |
| ← | `query.result` | One object per row: `action_id`, `command_id`, `created_at`, `plugin_id`, `tool`, `args`, `risk_tier`, `confirmation`, `status`, `error`, `undoable`, `undone` |
| ← | `action.started` / `action.finished` | The live rows |
| → | `action.undo` | `action_id` |
| ← | `error` | An undo that cannot be done, in one sentence |

The chain check has no messages yet. Two are proposed, and go into
`05-ipc-protocol.md` with T3.2: `actions.verify` (→, empty) and
`actions.verified` (←, `checked`, `ok`, and `problems`, each an `action_id` or
null with one sentence).

This feature adds no tools.

## 6. Risk tier and Guard rules

No tier of its own: reading the log does nothing, and an undo is rated as the
tool it calls.

- **An undo passes the Guard at its tool's tier.** Undoing a volume change is T1
  and runs. Undoing a file move is a file move, T2, and asks. The click on Undo
  is the request, not the confirmation.
- **No tool can undo, and no tool can read the log.** A model that could take
  back an action could hide one, and a page that asked for it would be obeyed by
  a model that believed it.
- The undo arguments come from Scout's own row and are checked against the tool's
  schema like any others: an old row may not match a newer plugin.
- Arguments are shown as text and never as markup. A file name or an address in
  them may be somebody else's words.

## 7. Privacy

- The panel shows arguments as they were stored, with sensitive ones already
  `***` (ADR 0009). There is nothing behind the mask to reveal.
- `undo_json` is **not** masked, since a masked value could not be put back. It
  stays in the encrypted database and never travels to the shell: the shell is
  told `undoable`, not how.
- INFO logs that an action was undone, with the plugin and tool, as it does for
  any action.
- Rows are kept 180 days unless the user changes it (`06-data-model.md` §2).

## 8. Acceptance criteria

- **AC1.** Given sixty recorded actions, when the panel opens, then the newest
  fifty are listed newest first and the rest come on asking for more.
- **AC2.** Given actions that ran, failed, were refused and were denied, when the
  panel lists them, then each shows its tier, its confirmation and its outcome.
- **AC3.** Given a sensitive argument, when its row is shown, then the value is
  masked and no frame has carried the undo data.
- **AC4.** Given a command that is running, when a tool starts and then finishes,
  then the row appears and settles without the panel being reopened.
- **AC5.** Given a volume change, when the user clicks Undo, then the volume goes
  back, a new row records it, and the first row is unchanged.
- **AC6.** Given an action with no undo data, or one already undone, when it is
  listed, then no Undo is offered, and an `action.undo` naming it is refused.
- **AC7.** Given an undo whose tool is T2, when the user clicks Undo, then the
  Guard still asks before anything changes.
- **AC8.** Given a log, when the user clicks Verify, then the panel says how many
  rows add up; given one whose rows were altered or whose end was removed, then
  it says so and names the first row that does not add up, if there is one.
- **AC9.** Given any loaded model, when it tries to undo an action or read the
  log, then there is no such tool.

## 9. Test plan

| Suite | What it covers |
| --- | --- |
| Unit | Row shape and masking; filters and the cursor; which rows may be undone |
| Integration | A command's live rows; an undo through the real Guard; a second undo refused |
| Evaluation | The commands in §11 call no tool |
| Safety | No tool undoes or reads the log; undo data never crosses the socket; an altered log is reported |
| Manual | A day of real use, read back in the panel |

## 10. Performance budget

| Stage | Target | Source |
| --- | --- | --- |
| Panel open to the first page shown | under 300 ms | This spec |
| Checking the chain, 10,000 rows | under 1 s, without holding up a command | This spec |
| An undo, once allowed | under 300 ms | `03-command-pipeline.md` §7 (tool execution) |

## 11. Evaluation commands

| Text | Language | Route | Expected tool calls |
| --- | --- | --- | --- |
| undo that | en-IN | llm | none, the panel does it |
| what did you just do | en-IN | llm | none |
| show me the action log | en-IN | llm | none, the panel is in the tray |
| take back the last change | en-IN | llm | none, the panel does it |
| did you open anything today | en-IN | llm | none |
| wapas karo | hinglish | llm | none, the panel does it |
| abhi kya kiya tumne | hinglish | llm | none |
| action log dikhao | hinglish | llm | none, the panel is in the tray |
| pichla change hata do | hinglish | llm | none, the panel does it |
| aaj kuch khola kya tumne | hinglish | llm | none |

These stay here and out of the golden set for now: it is fixed at 100 commands
(`07-quality.md` §1).

## 12. Open questions

- **How is an undo recorded?** The specs disagree. `05-ipc-protocol.md` §7
  answers `action.undo` with `status: "undone"`; ADR 0009 speaks of a row's
  status moving to `undone`; `06-data-model.md` §6 says rows are never updated
  and the undoing call is appended. This spec follows §6. What is missing is the
  link between the two rows. **The user has settled the principle: an undo is a
  new logged action, never an edit to history.** Proposed for the link, in an ADR
  with T3.2: a new column on the appended row naming the row it undoes, hashed
  only when it is set, so that every row already written still verifies.
  `status: "undone"` then stays a word in the frame and is never stored.
- **How long can an action be undone?** Not stated. Assumed: as long as its row
  exists. Putting back last week's volume is harmless; putting a file back a
  month later may surprise.
- **Should "undo that" work by voice?** The design spec says "undo for reversible
  ones" and nothing of how. Assumed: the panel only, because a spoken undo is
  either a tool, which §6 forbids, or a new kind of rule that calls the core
  directly. It is the first thing users will say, so it deserves a decision.
- **Nothing closes an app.** "Closed app reopened where possible" is wanted, and
  no tool in any plugin closes one, so there is no row for such an undo to belong
  to. Assumed: it arrives with the tool that closes apps, which the design spec
  puts at T3 when work is unsaved.
- `remember` and `start_mode` declare `undoable = true` and return no undo data,
  so the panel would never offer it. Either they store some or the flag goes.
- What if things have changed since? The volume was set to 30, then moved by hand
  to 80. Assumed: undo puts back the stored value regardless.
- `04-security-privacy.md` asks when the chain is checked and what happens if it
  breaks. §4.9 answers it: when the user asks, and Scout carries on. Whether it
  should also be checked unasked, once a day say, is still open.
