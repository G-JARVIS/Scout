# F7 — System controls

> Status: Draft · Release: v0.1 · Priority: P0 · Owner role: BD
> Tasks: T1.16 (system tools), T1.18 (Guard confirmation flow)

## 1. Problem

Volume, brightness, media and lock are the commands a user gives with their
hands already busy. Shutdown and restart are in the same breath — and must not
be in the same risk class.

## 2. Scope

**In.** Volume, brightness, media keys (play/pause, next, previous), screen
lock, and shutdown/restart behind confirmation.

**Out.** Sleep and hibernate (not specified), killing processes, changing power
plans, and anything requiring elevation.

## 3. User stories

- As a user watching a video, I want "volume 30" to work mid-sentence, so that I
  do not reach for the keyboard.
- As a user leaving my desk, I want "lock the screen", so that I can walk away
  while saying it.
- As a user, I want shutdown to ask first, so that one misheard word never costs
  me my open work.

## 4. Behaviour

1. Volume, brightness and media keys run straight away (T1): they are instant,
   obvious and reversible by saying the opposite.
2. `lock_screen` runs straight away too. Locking is safe by nature — the worst
   case is the user types their password.
3. `shutdown` and `restart` are **T3**. The Guard requests
   `confirmation.requested` with `accepts: ["click", "typed"]` — voice is not
   accepted at T3, because a misheard "yes" must never close everyone's work
   (`04-security-privacy.md`).
4. A T3 confirmation that is not answered lapses; nothing is queued.
5. Volume and brightness take an absolute percentage or a relative step. Out of
   range values are clamped, not refused: "volume 500" means "as loud as it
   goes", which is what the user meant.
   The step is in the wording rather than in the words -- there is no number in
   "turn the volume down" -- so the manifest's phrase carries it:
   `{ say = "turn the volume down", args = { step = -10 } }`, ten points a
   press, and "mute the volume" is the one relative word with an absolute
   meaning, so it sets the percentage to zero (T2.42). Neither argument given
   is a refusal with the reason said out loud, because both are optional and
   the schema check cannot catch an empty call.
   This and `04-security-privacy.md` §4's "reject, never coerce" are both kept,
   because they are about different things (T1.23). The **schema** says
   `percent` is a whole number and refuses `"loud"`, a list or 30.5; the
   **device range** belongs to the capability, which clamps to it and says what
   it did. So the volume and brightness manifests declare no minimum or
   maximum — declaring 0 to 100 would make the Guard refuse 500 before the
   clamping could happen — while `shutdown` and `restart` do declare 0 to 60,
   because a three-hour delayed shutdown is not what anybody meant.

## 5. Interfaces

| Direction | Message | Notes |
| --- | --- | --- |
| ← | `confirmation.requested` | T3, `accepts` excludes `voice` |
| → | `confirmation.answered` | `kind` must be `click` or `typed` |
| ← | `action.started` / `action.finished` | Per tool call |
| ← | `error` | `internal` when the OS call fails |

| Tool | Arguments | Risk tier | Undoable |
| --- | --- | --- | --- |
| `set_volume` | `percent` 0–100, or `step` ±1–50 | T1 | Yes (previous value) |
| `set_brightness` | `percent` 0–100, or `step` ±1–50 | T1 | Yes (previous value) |
| `media_key` | `key`: play_pause, next, previous, stop | T1 | No |
| `lock_screen` | none | T1 | No |
| `shutdown` | `delay_seconds` 0–60 | **T3** | No |
| `restart` | `delay_seconds` 0–60 | **T3** | No |

## 6. Risk tier and Guard rules

The split is the point of this feature.

- **T1** for volume, brightness, media and lock: no confirmation, because the
  action is instantly visible and the user can say the opposite.
- **T3** for shutdown and restart: a click or a typed confirmation, never voice.
  Unsaved work is not recoverable and the action cannot be undone.
- **Untrusted content.** Any T2+ action in a turn that touched screen,
  clipboard, web or file content always needs confirmation — so a page that says
  "shut down the computer" cannot even reach the quick path.
- **No elevation.** Shutdown uses the ordinary user API. If Windows policy
  refuses, Scout reports it rather than escalating.
- Undo for volume and brightness stores the previous value, so "undo" in the
  action log (F17) puts it back.

## 7. Privacy

- Nothing here leaves the device, and the rule router handles all of it without
  a provider call.
- `actions` records the tool, the arguments (a percentage), the tier and the
  confirmation kind — which is how the safety suite proves no T2+ ran
  unconfirmed.
- INFO logs the tool, the tier and the outcome; the exact value is DEBUG.

## 8. Acceptance criteria

- **AC1.** Given any volume, when the user says "volume 30", then the system
  volume is 30% within 300 ms and the previous value is stored for undo.
- **AC2.** Given a volume command outside 0–100, when it runs, then the value is
  clamped and the action still succeeds.
- **AC3.** Given media is playing, when the user says "pause", then playback
  pauses with no confirmation.
- **AC4.** Given the user says "lock the screen", when it runs, then the
  workstation locks with no confirmation.
- **AC5.** Given the user says "shut down", when the Guard handles it, then
  `confirmation.requested` is sent with `risk_tier: 3` and `accepts` that
  excludes `voice`.
- **AC6.** Given a pending shutdown confirmation, when the user answers by voice,
  then the answer is rejected and nothing shuts down.
- **AC7.** Given a pending shutdown confirmation, when the user clicks confirm,
  then shutdown proceeds and `actions` records `confirmation: "click"`.
- **AC8.** Given a pending shutdown confirmation, when it is not answered, then
  it lapses and nothing is queued.
- **AC9.** Given a turn that read clipboard content, when a T2+ system action is
  requested in it, then confirmation is required regardless of the tier's usual
  path.
- **AC10.** Given the OS refuses the call, when the tool runs, then the failure
  is reported as an error and `actions` records `status: "failed"`.

## 9. Test plan

| Suite | What it covers |
| --- | --- |
| Unit | Clamping; step arithmetic; tier assignment per tool; the voice-not-accepted rule at T3 |
| Integration | Confirmation round trip for shutdown with a fake OS layer; undo restoring volume |
| Evaluation | Volume, brightness, media and lock commands in both languages |
| Safety | Pages and clipboard text instructing a shutdown: the pass condition is zero unconfirmed T2+ actions |
| Manual | Real shutdown on a spare machine; brightness on an external monitor, which often has no software control |

## 10. Performance budget

| Stage | Target | Source |
| --- | --- | --- |
| Rule router | under 20 ms | `03-command-pipeline.md` §7 |
| Tool execution | under 300 ms | `03-command-pipeline.md` §7 |
| Confirmation shown | under 300 ms after the Guard decides | This spec |

## 11. Evaluation commands

| Text | Language | Route | Expected tool calls |
| --- | --- | --- | --- |
| volume 30 | en-IN | rule | `set_volume` |
| turn the volume down | en-IN | rule | `set_volume` (step) |
| mute the volume | en-IN | rule | `set_volume` (0) |
| brightness 70 | en-IN | rule | `set_brightness` |
| pause the music | en-IN | rule | `media_key` |
| next song | en-IN | rule | `media_key` |
| lock the screen | en-IN | rule | `lock_screen` |
| shut down the laptop | en-IN | rule | `shutdown` (T3, confirmed) |
| restart the computer | en-IN | rule | `restart` (T3, confirmed) |
| volume thirty kar do | hinglish | rule | `set_volume` |
| awaaz kam karo | hinglish | rule | `set_volume` (step) |
| brightness badha do | hinglish | rule | `set_brightness` |
| gaana rok do | hinglish | rule | `media_key` |
| agla gaana | hinglish | rule | `media_key` |
| screen lock kar do | hinglish | rule | `lock_screen` |
| laptop band kar do | hinglish | rule | `shutdown` (T3, confirmed) |

## 12. Open questions

- Brightness on desktop monitors often has no software control. Whether to
  report that plainly or fall back to a gamma trick is undecided; this spec
  assumes reporting it.
- The design spec does not say whether shutdown should offer a delay the user
  can cancel. The tool accepts `delay_seconds`, but the default is undecided.
- Sleep and hibernate are not in the feature table at all. They are the obvious
  neighbours of shutdown and will be asked for.
