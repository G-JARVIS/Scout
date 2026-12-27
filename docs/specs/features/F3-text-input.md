# F3 — Text input

> Status: Draft · Release: v0.1 · Priority: P0 · Owner role: IP
> Tasks: T1.7 (command box), T1.8 (submit path)

## 1. Problem

A voice assistant that only takes voice is useless in a library, in a shared
room, or when the user is on a call. The same commands have to work typed.

## 2. Scope

**In.** A `Ctrl+Space` command box: one line, 1–2000 characters, submitted to
the same pipeline as a spoken command, with the same routes and the same Guard.

**Out.** A full chat window with history (the panels, F17/F23), multi-line
drafting (F13), and the typed *confirmation* a T3 action requires — that is the
Guard's own input (F7), not this box.

## 3. User stories

- As a user in a quiet room, I want to type a command, so that I do not have to
  speak aloud.
- As a user whose accent trips the model, I want to type the command that keeps
  failing, so that I can still get it done.
- As a user, I want typed and spoken commands to behave identically, so that I
  do not learn two systems.

## 4. Behaviour

1. The box is at the foot of Scout's window. `Ctrl+Space` brings the window forward
   with the focus in the box.
2. Enter sends `command.submit` with the text and the current `session_id`, or
   null to start a new session. Escape sends nothing typed: it stops what is running,
   or closes what is open, or puts the window away (`08-design-system.md` §8). While a
   question is open or there is no core, Enter says so and what was typed stays.
3. The core creates the same `commands` row a transcript would, with the channel
   recorded as `text` (`06-data-model.md`: `sessions.channel`), then routes it
   exactly as a spoken command.
4. Replies come back as `reply.text`, and are shown in the conversation above the box
   (F9 §4); `spoken` is false when the user is muted or TTS is off (F4).
5. Text longer than 2000 characters is rejected by the box itself, before the
   frame is built, with the count shown. The core rejects it a second time: the
   protocol does not trust the shell's own validation.

## 5. Interfaces

| Direction | Message | Notes |
| --- | --- | --- |
| → | `command.submit` | `text` 1–2000 characters, `session_id` or null |
| ← | `command.routed` | Same shape as the spoken route |
| ← | `reply.text` | Shown in the conversation, above the box |
| ← | `clarification.requested` | Answered from the box when it is open |

This feature adds no tools.

## 6. Risk tier and Guard rules

No tier of its own: a typed command runs the same tools as a spoken one, at the
same tiers. Two rules:

- Typing is **not** a confirmation. A T2 action requested by typed command still
  needs its own confirmation step; "they typed it, so they meant it" is exactly
  the reasoning that makes a pasted instruction dangerous.
- Text **pasted** into the box is still user content, but a turn that then reads
  clipboard or screen content becomes untrusted and the Guard's untrusted-content
  rule applies to the whole turn (`04-security-privacy.md`).

## 7. Privacy

- The text is stored in `commands.text` in the encrypted database, like a
  transcript.
- The box's content is logged at DEBUG only, masked, and never at INFO.
- The box is a local window; nothing is sent anywhere until the route needs a
  provider, and then only what that route sends.

## 8. Acceptance criteria

- **AC1.** Given Scout is running, when the user presses `Ctrl+Space`, then the
  box opens focused within 150 ms, over the focused application.
- **AC2.** Given the box is open with text, when the user presses Enter, then
  `command.submit` is sent once and the box clears.
- **AC3.** Given the box is open, when the user presses Escape, then it closes
  and nothing is sent.
- **AC4.** Given an empty box, when the user presses Enter, then nothing is sent.
- **AC5.** Given 2001 characters, when the user tries to submit, then the box
  refuses and shows the count.
- **AC6.** Given a typed command that maps to a T2 tool, when it is submitted,
  then a confirmation is still requested.
- **AC7.** Given the same command typed and spoken, when both are run, then both
  take the same route and call the same tools.
- **AC8.** Given the box is open and muted, when a reply arrives, then the text
  is shown with `spoken: false` and nothing is read aloud.

## 9. Test plan

| Suite | What it covers |
| --- | --- |
| Unit | Length bounds on both sides; session handling for a null `session_id` |
| Integration | Typed command through routing to a tool call; clarification answered from the box |
| Evaluation | The golden set runs through this path as well as the spoken one, which is how it stays deterministic in CI |
| Safety | Pasted text carrying hidden instructions is treated as content, and any T2+ in that turn is confirmed |
| Manual | Box over a full-screen application; IME input; very long paste |

## 10. Performance budget

| Stage | Target | Source |
| --- | --- | --- |
| Box open after the hotkey | under 150 ms | This spec (the design spec gives no figure) |
| Submit to `command.routed` | under 20 ms on the rule route | `03-command-pipeline.md` §7 |

## 11. Evaluation commands

| Text | Language | Route | Expected tool calls |
| --- | --- | --- | --- |
| open notepad | en-IN | rule | `open_app` |
| lock the screen | en-IN | rule | `lock_screen` |
| search for ieee paper format | en-IN | rule | `web_search` |
| summarise this paragraph for me | en-IN | llm | none |
| what did i do yesterday | en-IN | llm | none |
| notepad khol do | hinglish | rule | `open_app` |
| screen lock kar do | hinglish | rule | `lock_screen` |
| ieee paper format dhundo | hinglish | rule | `web_search` |
| isko chhota karke likho | hinglish | llm | none |
| kal kya kiya tha maine | hinglish | llm | none |

## 12. Open questions

- The design spec does not say whether the box keeps a history of recent
  commands, or whether Up recalls the last one. Assumed: no history in v0.1.
- ~~Whether the box should stay open to show the reply, or close on submit, is a
  UI decision taken with F9.~~ **Answered in T1.9: it stays open.** §4.4 of this
  spec already says the reply "is shown in it", which a box that closes on
  submit cannot do. Escape closes it, and submitting clears the line so the
  next command can be typed without reaching for the key again.
- No behaviour is specified for `Ctrl+Space` while a capture is open: this spec
  assumes the capture is cancelled and the box takes over.
