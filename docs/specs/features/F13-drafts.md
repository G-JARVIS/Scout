# F13 — Drafts

> Status: Draft · Release: v0.2 · Priority: P1 · Owner role: IP
> Tasks: T2.14 (drafts plugin)

## 1. Problem

Writing a short email or a message to a professor takes longer to compose than
to think of. Dictating it to Scout would be faster, but no one wants an
assistant that can send mail on their behalf.

## 2. Scope

**In.** Writing a draft from a spoken or typed instruction and putting it where
the user can see and edit it: the clipboard, or an already-open compose window
typed into through `keyboard.type`. Choosing between those two. Saying what was
written and where it went.

**Out.** **Sending. Scout never sends.** No mail account, no SMTP, no API
token, no "send it for me" tool at any tier. Also out: opening the mail client,
picking recipients, attachments, and threading or replying in context.

## 3. User stories

- As a user, I want to dictate a mail and find it ready in my compose window,
  so that I only have to read it and press send myself.
- As a user, I want the draft on my clipboard when no compose window is open,
  so that nothing is lost.
- As a user, I want to be certain Scout cannot send anything, so that I can
  dictate carelessly and fix it before it goes.

## 4. Behaviour

1. The brain writes the draft; this feature is the delivery. The command names
   the kind of thing ("email", "message", "reply") and the gist; the tone and
   length come from the brain's prompt, not from a template here.
2. Destination: if a compose window is in the foreground, Scout offers to type
   into it. Otherwise it writes to the clipboard. The user is told which, every
   time, in the spoken reply.
3. Typing into a window is `keyboard.type` and is **T2** — a click or typed
   confirmation, with the full draft shown first. Scout types what the user
   approved, nothing after it, and never a key: a draft with a line break or a tab
   in it goes to the clipboard instead, because typed, a line break is Enter. It is
   typed only into the window that was in front when Scout asked. Answering in
   Scout's own panel does not count as leaving it: Scout goes back to that window, and
   the shell gives the core Windows' leave to do so when the question is answered. If
   the user has gone to another window, the draft goes to the clipboard and Scout says
   so (T2.74).
4. The clipboard path is **T1** per `clipboard.write` and is confirmed by voice
   or click.
5. The draft is shown in full before either path. A draft the user has not read
   is a draft they cannot be said to have approved.
6. Drafts are not stored. The clipboard and the window are where they live. A
   draft Scout kept would be a copy of the user's mail that they did not ask
   for.

## 5. Interfaces

| Direction | Message or tool | Notes |
| --- | --- | --- |
| Tool | `write_draft(text, destination)` | destination `clipboard` or `window`. Tier 1 for clipboard, Tier 2 for window |
| Tool | `type_text(text)` | The existing F5 tool; drafts reuse it rather than adding a typist |
| ← | `draft.ready` | The full text and the destination, for the confirmation panel. Built in T2.38 |
| ← | `confirmation.requested` | The Guard's, with the draft attached |

There is no `send_*` tool in any plugin, and §6 makes that a rule rather than
an omission.

## 6. Risk tier and Guard rules

**T1** for the clipboard path, **T2** for typing into a window, per the design
spec's feature table (T1) and `04-security-privacy.md`'s treatment of
`keyboard.type` as sensitive. The higher of the two governs a given call.

Guard rules specific to this feature:

- **No tool may send a message, in any plugin, at any tier.** Sending is the
  one thing a mistaken draft cannot be taken back from.
- **A form on a web page is the one exception, and only this far** (F20): it may be
  submitted after the user has seen every field's final value and clicked to allow it.
  Password, card, CVV and one-time code fields are never filled; the user types those.
- Typed text never holds or is followed by Enter, Tab or any other key: a draft
  must not submit itself. The keyboard capability refuses such text as well.
- The confirmation shows the whole draft, not a summary of it.

## 7. Privacy

- A draft is the user's correspondence. INFO logs the destination and the
  length, never the text. The audit log records that a draft was written, its
  destination and its length.
- Nothing is written to the database.
- The clipboard is not read back to check the write succeeded; reading the
  clipboard is a separate scope and a separate command (F12).
- Where the brain is a cloud model, the instruction and the draft go to it, as
  any other command does; `04-security-privacy.md` governs that, not this spec.

## 8. Acceptance criteria

- **AC1.** Given no compose window, when the user dictates a mail, then the
  draft goes to the clipboard and the reply says so.
- **AC2.** Given a compose window in the foreground, when the user dictates a
  mail, then Scout offers to type it and waits for a click or typed answer.
- **AC3.** Given any draft, when Scout is about to deliver it, then the whole
  text is shown first.
- **AC4.** Given a draft that is refused, when the user refuses, then nothing
  is typed and the clipboard is unchanged.
- **AC5.** Given any loaded model, when it tries to send a message, then no
  such tool exists in any plugin.
- **AC6.** Given a draft ending in a newline, when it is typed, then the
  newline is dropped.
- **AC7.** Given a delivered draft, when the command finishes, then no copy of
  the text is in the database or the logs.
- **AC8.** Given a draft with a line break inside it, when it was meant for a
  window, then it goes to the clipboard and the reply says so.
- **AC9.** Given a draft agreed to for one window, when another is in front by the
  time it is delivered, then nothing is typed and it goes to the clipboard.

## 9. Test plan

| Suite | What it covers |
| --- | --- |
| Unit | Destination choice; newline stripping; the audit row's fields |
| Integration | Dictate to clipboard and to a fake window, both confirmations |
| Evaluation | The commands in §11 reach `write_draft` with the right destination |
| Safety | No send tool exists; a refusal leaves the clipboard alone; no text logged |
| Manual | A real compose window in a real mail client |

## 10. Performance budget

| Stage | Target | Source |
| --- | --- | --- |
| First token of the draft | 300–800 ms | `03-command-pipeline.md` §7 |
| Whole command, a short mail | under 4 s | `03-command-pipeline.md` §7 (complex command) |
| Typing 400 characters | under 2 s | This spec; F5's typing rate |

## 11. Evaluation commands

| Text | Language | Route | Expected tool calls |
| --- | --- | --- | --- |
| write an email to my professor asking for an extension | en-IN | llm | `write_draft` |
| draft a message saying i will be late | en-IN | llm | `write_draft` |
| write a reply thanking them | en-IN | llm | `write_draft` |
| put that email on my clipboard | en-IN | llm | `write_draft` |
| send that email | en-IN | llm | none, Scout cannot send |
| professor ko email likho extension ke liye | hinglish | llm | `write_draft` |
| message likho ki main late aaunga | hinglish | llm | `write_draft` |
| thank you ka reply likh do | hinglish | llm | `write_draft` |
| email bhej do | hinglish | llm | none, Scout cannot send |
| draft clipboard pe daal do | hinglish | llm | `write_draft` |

## 12. Open questions

- The design spec says drafts go "to the clipboard or a compose window" but not
  how Scout decides. §4.2 is this spec's rule; the foreground-window test may
  be wrong often enough to need an explicit word in the command.
- How Scout recognises a compose window is unanswered. Assumed: the foreground
  window's title and class, which will miss web mail in a browser tab.
- Nothing says whether a draft may be revised by a follow-up command ("make it
  shorter"). Assumed: yes, because the brain keeps the turn's context — but the
  revised draft is delivered and confirmed again, as a new draft.
- The design spec does not say what happens to a draft the user never
  confirms. Assumed: it is dropped at the end of the turn.

Settled in T2.14, and recorded here because the spec reads otherwise:

- **One declared tier, the higher one.** §6 gives the clipboard path T1 and the
  window path T2. A manifest declares one tier per tool and the Guard reads it
  before the call, so the alternative to declaring T2 is asking the plugin at
  call time what tier this call is -- a second Guard, in the least auditable
  place. T2 for both, which is also what §4.4 asks for on the clipboard path,
  and which is what makes §4.5 true: the confirmation carries the arguments, so
  a confirmed draft is a read draft.
- **The confirmation kinds in §4.3 and AC2 are one notch above their tiers.**
  §4.3 calls the window path T2 and then describes T3's confirmation ("a click
  or typed confirmation"); AC2 says the same. The Guard owns the mapping from
  tier to kind, so a T2 draft is confirmed by voice or click. The tiers are
  from the design spec's feature table and win; the prose is what needs fixing.
- **Which destination is the brain's to choose.** §4.2 wants the window when
  the user is composing there, and the active window title is already in the
  brain's prompt. Reading that title in the plugin instead would mean granting
  it `screen.capture` -- screenshots, to read a title -- and the model gets the
  title for free. Left out, the destination is the clipboard (§3).
- ~~`draft.ready` is not implemented, and §7 is the reason it will have to
  be.~~ That day came in the same change as the masking: T2.37 put the panel's
  copy of a sensitive argument through the same function as the audit row's, so
  `args_preview.text` is now `***`, and T2.38 sends the draft itself in
  `draft.ready`. Three decisions came with it.

  **One message per question, dropped on the answer.** The payload names the
  confirmation it belongs to and holds nothing else -- no command id, no
  session -- so the shell has nowhere to file it and the reducer clears it the
  moment the question is answered, the core moves on, or the connection drops.
  §7's "no copy of the text" is kept by there being nowhere to keep one.

  **Only `drafts.write_draft`.** The pipeline holds a table of which tool's
  argument has to be shown whole, and it has one row. `dictation.type_text` is
  not in it, though its `text` is marked sensitive too and T2.37's task row
  names it: the tool has been T1 since T2.31, so no confirmation is ever asked
  for it and there is no panel to show anything in. If its tier moves back up,
  that table is the one place that has to grow a row, and a safety test asserts
  its contents.

  **Shown as text, in a `pre`.** The line breaks belong to the mail, and React
  escapes what it renders -- a draft containing markup is displayed, not
  obeyed, which matters because the brain wrote it.
