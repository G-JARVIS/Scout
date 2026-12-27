# F9 — Orb and tray

> Status: Draft · Release: v0.1 · Priority: P0 · Owner role: IP
> Tasks: T1.19 (orb), T1.20 (tray menu), T1.21 (confirmation panel)

## 1. Problem

A voice assistant with no visible state is unnerving: the user cannot tell
whether it is listening, thinking, or has quietly died. The orb is how Scout
says what it is doing without saying anything.

## 2. Scope

**In.** The floating orb and its seven states, the microphone level animation,
the tray icon and menu, and the confirmation panel the Guard needs for clicked
confirmations.

**Out.** The action log and undo panel (F17), settings and onboarding (F18), and
the usage dashboard (F23).

## 3. User stories

- As a user, I want to see at a glance whether Scout is listening, so that I am
  never talking to something that is not.
- As a user, I want a confirmation I can click, so that a risky action never
  depends on a word being heard correctly.
- As a user, I want to quit or mute from the tray, so that I am never stuck with
  it running.

## 4. Behaviour

1. The orb reflects `state.changed`: `idle`, `listening`, `transcribing`,
   `thinking`, `confirming`, `acting`, `speaking`
   (`05-ipc-protocol.md` §5). While `listening` and while `speaking`, it animates
   with `level`, which is the microphone's or the voice's. A spoken command goes
   `listening`, `transcribing`, `acting`, `speaking`, `idle`; with a model it is
   `thinking` before each action and after it, and `confirming` while a question
   is open.
2. The orb is a small window of its own, always on top. It can never take the
   focus, so it does not change which window a command is about. While Scout is
   idle, clicks go through it to the window underneath. In every other state a
   click on it opens Scout's own window. "Move the orb" in the tray makes it
   draggable until it is let go; where it was left is the setting
   `orb_position`. A place on a screen that is no longer there is not used: the
   orb goes back to its corner, bottom right, above the taskbar.
3. The tray menu offers: open Scout, settings, turn the microphone off or on, turn the wake
   word on or off, move the orb, and quit. What it says about the microphone and the
   wake word is what the core last said. A click on the icon opens Scout. Closing Scout's window puts
   it away and leaves Scout running, because the connection to the core lives in
   it; quit is what ends Scout.
4. `confirmation.requested` opens the confirmation panel showing the one-line
   question, which names the action and its target; the plugin and tool the core
   will run; the risk tier; why the Guard asked; the masked `args_preview`; and
   a mark when the turn involved untrusted content. Buttons follow `accepts`: a T3 request offers no
   voice option at all.
   The card takes the focus itself, "Don't allow" comes before "Allow", and "Allow"
   cannot be pressed for the first half second, so neither an Enter nor a click that
   was meant for something else is an answer. The mark for untrusted content is beside
   the buttons and never scrolls out of sight. When Scout's window is away it is
   brought in front for the question without taking the focus, and is put away again
   once Scout has done what was allowed. Before that it only stops being on top: a
   draft goes back to the window behind it (F13 §4.3).
5. **Scout's window** shows the conversation: what was said, what Scout answered, and
   each action as it runs, with Undo where the core offers it. Only what has happened
   since the window was opened is there, the last 200 entries, and dictated text never
   is. The log is the record (F17). Activity, tasks, memory, usage and settings are a
   click away in the same window, and no tool opens any of them.
6. If the core connection drops, the orb shows a disconnected state rather than
   idle — a dead core must not look like a resting one. The shell reconnects
   with a fresh token and port (`05-ipc-protocol.md` §2).

## 5. Interfaces

| Direction | Message | Notes |
| --- | --- | --- |
| ← | `state.changed` | Drives the orb; `level` animates it |
| ← | `confirmation.requested` | Opens the panel; `accepts` decides the buttons |
| → | `confirmation.answered` | `kind: "click"` or `"typed"`; typed counts only for the word "yes" |
| ← | `action.started` / `action.finished` | Progress while `acting` |
| ← | `shutdown` | Core is going away; show it |
| → | `mic.mute`, `mode.activate`, `cancel` | From the tray and the orb |

This feature adds no tools: the shell asks the core, it never acts itself.

## 6. Risk tier and Guard rules

No tier — the shell performs no action. But it carries two of the Guard's
guarantees, so it has rules of its own:

- **The panel shows the masked preview, never raw arguments.** `args_preview`
  arrives masked and is displayed as received; the shell never asks for more.
- **The buttons are exactly `accepts`.** A T3 confirmation offers click or typed
  only. The shell may not add a voice option, and a `confirmation.answered` with
  a `kind` outside `accepts` is refused by the core anyway — both sides, as the
  protocol requires.
- **Untrusted turns are marked.** When `untrusted` is true, the panel says where
  the content came from, because that is the case where a user most needs to know
  why they are being asked at all.

## 7. Privacy

- The shell holds no secrets and no database key. It receives only what the core
  sends, already masked.
- The orb's position and size are non-secret settings in `config.toml`.
- Nothing the orb displays is logged by the shell; the core logs the state
  changes it sent.

## 8. Acceptance criteria

- **AC1.** Given a capture opens, when `state.changed` arrives, then the orb
  shows `listening` and animates with the microphone level.
- **AC2.** Given each of the seven states, when it arrives, then the orb shows a
  visibly distinct state for it.
- **AC3.** Given the orb is idle, when the user clicks through it, then the click
  reaches the window underneath.
- **AC4.** Given the user chose "Move the orb" and dragged it, when Scout restarts, then it reappears
  where it was left.
- **AC5.** Given a T2 confirmation with `accepts: ["click", "voice"]`, when the
  panel opens, then both options are offered and the masked preview is shown.
- **AC6.** Given a T3 confirmation, when the panel opens, then no voice option is
  offered.
- **AC7.** Given a confirmation whose turn is untrusted, when the panel opens,
  then it says the turn involved untrusted content.
- **AC8.** Given the core connection drops, when the shell notices, then the orb
  shows disconnected, not idle, and a reconnect is attempted.
- **AC9.** Given the tray menu, when the user chooses quit, then the core is
  asked to shut down and both processes exit.

## 9. Test plan

| Suite | What it covers |
| --- | --- |
| Unit | State-to-appearance mapping; buttons derived from `accepts`; the masked preview rendered as received |
| Integration | Orb driven by real IPC frames; confirmation round trip; reconnect after the core restarts |
| Evaluation | Not applicable: the golden set asserts routes and tool calls, not pixels |
| Safety | A confirmation whose summary contains injected text is displayed as text, never interpreted as markup or an instruction |
| Manual | Orb over full-screen applications and games; tray on a 125% and 150% display; dark and light themes |

## 10. Performance budget

| Stage | Target | Source |
| --- | --- | --- |
| State change to orb update | under 50 ms | This spec (the design spec gives no figure) |
| Confirmation panel open | under 300 ms | This spec |

## 11. Evaluation commands

The orb and tray have no commands of their own; these exercise the states the
orb must show and the panel it must open.

| Text | Language | Route | Expected tool calls |
| --- | --- | --- | --- |
| cancel that | en-IN | rule | none — returns the orb to idle |
| yes | en-IN | rule | none — answers a pending confirmation |
| no | en-IN | rule | none — denies a pending confirmation |
| what are you doing | en-IN | llm | none |
| quit scout | en-IN | rule | `quit` |
| rehne do | hinglish | rule | none — cancels |
| haan kar do | hinglish | rule | none — answers a pending confirmation |
| nahi | hinglish | rule | none — denies |
| kya kar rahe ho | hinglish | llm | none |
| scout band karo | hinglish | rule | `quit` |

## 12. Open questions

- ~~The design spec describes orb states but no colours or shapes.~~ **Answered in
  T3.33:** `08-design-system.md` §4.
- ~~Click-through while idle and draggable at the same time is a conflict.~~
  **Answered in T3.33:** "Move the orb" in the tray, so that an orb in the way of
  a button never swallows the click by accident.
- ~~Whether the panel is a separate window or an expansion of the orb.~~ **Answered
  in T3.33:** a separate window. The orb cannot take the focus, and a question
  that is answered with a key has to.
- ~~"Disconnected" is not one of the protocol's seven states.~~ **Answered in
  T1.26:** an eighth local state in the shell. The core cannot send a frame
  saying it is gone, so only the shell can know, and a protocol state nobody
  could ever send would be a field that is always a lie.
- Quitting has no shell-to-core message: `shutdown` travels core → shell, and
  the core is the shell's child, so AC9 is met by stopping the child and then
  exiting. If the core should ever outlive a shell restart, the protocol needs
  a message for it (T1.27).
