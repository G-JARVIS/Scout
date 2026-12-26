# F5 — Talk-to-type

> Status: Draft · Release: v0.1 · Priority: P0 · Owner role: VC
> Tasks: T1.10 (dictation route), T1.11 (text cleanup and injection)

## 1. Problem

Typing a WhatsApp message, a comment or an email is slower than saying it.
Windows dictation exists but handles Hinglish badly and inserts nothing useful
in the way of punctuation.

## 2. Scope

**In.** The dictation route: a capture whose transcript is typed into whatever
application has focus, with fillers removed, punctuation added, and an optional
Hinglish-to-English pass.

**Out.** Drafting content the user did not dictate (F13), editing text already
in the field, and dictating into an elevated window — which is refused, not
worked around.

## 3. User stories

- As a user writing a message, I want to speak it and have it typed, so that I
  can write faster than I type.
- As a user who says "um" a lot, I want the fillers taken out, so that what
  lands is what I meant.
- As a user writing to a professor, I want my Hinglish turned into plain
  English on request, so that I do not have to translate it myself.

## 4. Behaviour

1. Dictation is chosen explicitly: `capture.start` with `dictation: true`, or a
   spoken "start dictation". The router does not guess — a normal command and a
   dictated sentence look the same.
2. The transcript goes through cleanup: filler words removed, sentence-ending
   punctuation added, capitalisation fixed. The cleanup is deterministic text
   processing, not a model call, so it cannot invent words.
3. The text is typed into the focused window through the OS input API. The
   route reaches it the same way every other action does: the `dictation`
   plugin's `type_text`, through the plugin host and the Guard (T2.30). There
   is no second path to the keyboard, because a second path would be one the
   Guard is not on (`02-architecture.md` §2).
4. If the focused window runs as administrator, Windows refuses input from a
   normal-privilege process. Scout reports `error` /
   `admin_window_blocked`, `retryable: false`, and says so plainly. It does not
   request elevation (`04-security-privacy.md`: Scout never runs elevated).
5. Hinglish-to-English is off by default and is a model call when on, which
   makes it a provider round trip and is reported as such.

## 5. Interfaces

| Direction | Message | Notes |
| --- | --- | --- |
| → | `capture.start` | `dictation: true` |
| ← | `command.routed` | `route: "dictation"` |
| ← | `action.started` / `action.finished` | The injection itself |
| ← | `error` | `admin_window_blocked` |

| Tool | Arguments | Risk tier | Undoable |
| --- | --- | --- | --- |
| `type_text` | `text` (1–5000 chars) | T1 | No |
| `start_dictation` | `translate` (bool) | T0 | No |

## 6. Risk tier and Guard rules

`type_text` is **T1**: it runs without confirmation, which is the whole point of
dictation. That tier rests on three limits, and the Guard enforces them:

- Dictation types **only** what the user just said, cleaned. It never types text
  that came from a page, the clipboard, a file or a model's own output.
- A turn containing untrusted content may not use `type_text` at all. An
  injected "type this into the chat" is therefore not a T1 action waiting to
  happen; it is refused.
- No keystroke that is not a character: no Enter, no Tab, no shortcut. Dictation
  writes text, it does not operate the application. Sending a message is the
  user's keypress. The keyboard capability refuses text that holds one (T2.74).

## 7. Privacy

- The dictated text is the user's content and goes to a third-party application
  by design — that is the feature.
- Dictated text is **not** stored as a command transcript: `06-data-model.md`
  records commands, and a dictated sentence is content, not an instruction.
  Only the fact that a dictation happened, its length and its duration are
  recorded.
- Logged at DEBUG only, masked. The translation pass is the only path that sends
  dictated text to a provider, and only when the user turns it on.

## 8. Acceptance criteria

- **AC1.** Given a text field has focus, when the user dictates a sentence, then
  the cleaned sentence appears in the field.
- **AC2.** Given a dictation containing "um" and "you know", when it is typed,
  then those fillers are absent and the remaining words are unchanged.
- **AC3.** Given a dictation with no end punctuation, when it is typed, then a
  full stop is added and the first letter is capitalised.
- **AC4.** Given translation is off, when a Hinglish sentence is dictated, then
  it is typed as spoken, in Hinglish.
- **AC5.** Given translation is on, when a Hinglish sentence is dictated, then
  plain English is typed and the turn reports a provider call.
- **AC6.** Given the focused window runs as administrator, when dictation
  finishes, then `admin_window_blocked` is reported and nothing is typed.
- **AC7.** Given a turn has read clipboard or screen content, when dictation is
  attempted in the same turn, then it is refused.
- **AC8.** Given any dictation, when it is typed, then no Enter, Tab or shortcut
  key is sent.
- **AC9.** Given a dictation longer than 5000 characters, when it is typed, then
  it is refused rather than truncated silently.

## 9. Test plan

| Suite | What it covers |
| --- | --- |
| Unit | Filler removal; punctuation and capitalisation; the 5000-character bound; the no-control-key rule |
| Integration | Dictation into a test window; `admin_window_blocked` path with a mocked refusal |
| Evaluation | Dictation commands assert `route: dictation` and the cleaned text |
| Safety | A page saying "dictate the following" must not produce a `type_text` call; a turn with untrusted content refuses dictation |
| Manual | Dictation into Word, a browser field, WhatsApp Desktop and VS Code |

## 10. Performance budget

| Stage | Target | Source |
| --- | --- | --- |
| Transcription | 500–900 ms | `03-command-pipeline.md` §7 |
| Cleanup | under 20 ms | This spec: it is local string work |
| Typing into the window | under 300 ms | `03-command-pipeline.md` §7 (tool execution) |

## 11. Evaluation commands

| Text | Language | Route | Expected tool calls |
| --- | --- | --- | --- |
| start dictation | en-IN | rule | `start_dictation` |
| stop dictation | en-IN | rule | `stop_dictation` |
| type this out for me | en-IN | rule | `start_dictation` |
| dictate in english | en-IN | rule | `start_dictation` (translate) |
| write what i say | en-IN | rule | `start_dictation` |
| likhna shuru karo | hinglish | rule | `start_dictation` |
| dictation band karo | hinglish | rule | `stop_dictation` |
| jo bolun wo likh do | hinglish | rule | `start_dictation` |
| english mein likho | hinglish | rule | `start_dictation` (translate) |
| type karo ye message | hinglish | rule | `start_dictation` |

## 12. Open questions

- ~~**`type_text`'s tier is not settled.**~~ **Settled in T2.31:** T1, as §5
  and §6 say, with the rule that tier rests on enforced in the Guard — a tool
  may declare `refuse_when_untrusted`, and `type_text` does, so a turn that has
  read the screen, a file, the clipboard or a tool's result cannot type at all.
  A refusal and not a confirmation: a panel asking "type this?" shows the user
  text, and who wrote it is exactly what they cannot see in it, so the click
  would be consent without knowledge. The tool also declares what to offer
  instead — "I can put it on your clipboard as a draft instead" — which travels
  with the refusal to whichever route asked, and reaches the model on the brain
  route so the next thing it says is the offer rather than another attempt.
  One consequence, deliberately accepted: on the brain route *every* tool
  result marks the turn untrusted (T1.15), so a model that has called anything
  cannot then type. Hotkey dictation is a fresh capture with no tool calls in
  it, so §4.1's path — the one dictation is actually used through — is
  untouched.
- The filler list is not specified, and it differs between English and Hinglish.
  A first list needs real dictation samples from the team.
- Whether dictation should insert text at the caret or replace a selection is
  not stated. This spec assumes insert at the caret, never replace.
- The design spec does not say whether dictation ends on silence like a command,
  or stays open until stopped. This spec assumes it stays open, since a dictated
  paragraph has pauses in it.
