# F1 — Activation

> Status: Draft · Release: v0.1 · Priority: P0 · Owner role: VC
> Tasks: T1.1 (hotkey), T1.2 (capture and silence), T1.3 and T1.4 (wake word),
> T1.11 (hard mute), T1.33 (the custom phrase), T3.36 (run by the core)

## 1. Problem

Reaching for the mouse to start talking defeats the point. Scout has to start
listening the moment the user decides to speak, without taking over the
keyboard or the microphone when they have not.

## 2. Scope

**In.** The push-to-talk hotkey (default `Ctrl+Alt+Space`), the optional
on-device "Hey Scout" wake word, the tray and orb click as a third trigger, hard
mute, and the capture window that each of them opens.

**Out.** Transcription (F2), the command box (F3), voice verification of *who*
spoke (F24, later). Nothing here identifies a speaker: the hotkey trusts whoever
is at the keyboard, and the wake word trusts whoever is in the room, which is
why no tier above T1 may be authorised by voice alone.

## 3. User stories

- As a user typing in another app, I want to hold one key and speak, so that I
  never lose focus on what I was doing.
- As a user with my hands full, I want to say "Hey Scout", so that I can start a
  command from across the desk.
- As a user in a meeting, I want one click to mute the microphone completely, so
  that I am certain nothing is being heard.

## 4. Behaviour

1. The shell registers the hotkey with Windows and sends `capture.start` with
   `trigger: "hotkey"` when it goes down.
2. The core opens the microphone, publishes `TriggerEvent`, and reports
   `state.changed` with `state: "listening"` and a microphone `level` the orb
   animates.
3. Capture ends on whichever comes first: the key released (`capture.stop`),
   **0.8 s of silence**, or the **30 s** cap. Silence and the cap are decided in
   the core, as `05-ipc-protocol.md` §5 requires — the shell does not time audio.
4. The wake word runs on the device, continuously, on a short ring buffer. A
   detection opens exactly the same capture window with
   `trigger: "wake_word"`. It listens only when four rules allow it, in this
   order: the user has not turned it off, Scout is not muted, no command is in
   flight, and the laptop is plugged in — or the user has asked for it on
   battery (`settings.wake_word_on_battery`). The first rule that fails is the
   one reported, so the tray can say why it is quiet.
5. `settings.wake_word` carries the choice in one of three forms: `off`, which is
   the default because "on" is an open microphone for as long as Scout runs,
   `bundled`, or `custom:<file>.onnx` naming a model in Scout's models folder.
   A custom model is read from that folder only, never from a path the settings
   file points at. A change takes effect while Scout is running: turning the
   wake word off closes the device, and turning it on opens it again.
6. Hard mute (`mic.mute`) releases the microphone device and stops the wake-word
   listener. Nothing re-opens it until mute is lifted: a muted Scout is mute in
   the operating system's eyes too, not only in its own.
   A recording that is going on ends there and is thrown away. A command that was
   already heard goes on.
7. If the microphone cannot be opened, the core answers with
   `error` / `mic_unavailable`, `retryable: true`, and the orb returns to idle.
   The wake word tries again every five seconds, and says nothing meanwhile.
8. The core tells the shell what is so, on every connection and on every change:
   `settings.changed` with `wake_word`, with `mic.muted`, and with
   `wake_word.state`, which is `listening`, `off`, `muted`, `on_battery` or
   `unavailable`. A command in flight is not one of them: the orb is showing it.

## 5. Interfaces

| Direction | Message | Notes |
| --- | --- | --- |
| → | `capture.start` | `trigger` is `hotkey`, `wake_word` or `ui` |
| → | `capture.stop` | `reason` is `hotkey_released` or `ui` |
| → | `mic.mute` | Hard mute, both directions |
| → | `cancel` | `source: "escape"` abandons the capture |
| ← | `state.changed` | `listening`, with `level` 0.0–1.0 |
| ← | `error` | `mic_unavailable` |
| ← | `settings.changed` | `wake_word`, `mic.muted` and `wake_word.state` (§4.8) |

This feature adds no tools.

## 6. Risk tier and Guard rules

No tier: activation performs no action the Guard rates. Two rules it must still
honour:

- A wake-word trigger is **not** an identity. A turn started by voice carries no
  more authority than one started by the hotkey, and T2+ still needs its own
  confirmation (`04-security-privacy.md`).
- Hard mute outranks everything, including a pending confirmation. A confirmation
  waiting on a spoken "yes" lapses when the microphone is muted rather than
  waiting for audio that cannot arrive.

## 7. Privacy

- Audio is held in memory only, for the length of the capture window, and is
  never written to disk (`04-security-privacy.md`: raw audio is never logged at
  any level).
- The wake-word buffer holds at most the seconds needed to detect the phrase and
  is overwritten continuously.
- INFO logs the trigger kind and the capture duration. Not the audio, not a
  transcript.
- The orb's `level` is a single number, sent to the local shell only.

## 8. Acceptance criteria

- **AC1.** Given Scout is idle, when the user holds the hotkey, then the orb
  shows `listening` within 100 ms and the microphone is open.
- **AC2.** Given a capture is open, when the user releases the hotkey, then
  capture stops and the state leaves `listening` without waiting for silence.
- **AC3.** Given a capture is open and the user stops talking, when 0.8 s of
  silence passes, then capture stops by itself.
- **AC4.** Given a capture is open, when 30 s have elapsed, then capture stops
  and the user is told the limit was reached.
- **AC5.** Given the wake word is enabled, when the user says "Hey Scout", then a
  capture opens with `trigger: "wake_word"`.
- **AC6.** Given the wake word is disabled, when the user says "Hey Scout", then
  nothing happens and no audio is processed beyond the detector's own buffer.
- **AC7.** Given Scout is muted, when the user holds the hotkey, then no capture
  opens and the shell says Scout is muted.
- **AC8.** Given the microphone is in use by another application, when the user
  triggers a capture, then `error` / `mic_unavailable` arrives and the orb
  returns to idle.
- **AC9.** Given a capture is open, when the user presses Escape, then the
  capture is abandoned and nothing is transcribed.

## 9. Test plan

| Suite | What it covers |
| --- | --- |
| Unit | Silence detection at the 0.8 s boundary; the 30 s cap; mute releasing the device; trigger-to-event mapping |
| Integration | Hotkey down and up through the real IPC pair, orb state transitions, cancel mid-capture |
| Evaluation | Every golden command begins with a trigger; the suite asserts the route, not the trigger |
| Safety | A page or clipboard that contains the text "Hey Scout" must never start a capture: the detector hears audio, not text |
| Manual | Hotkey while another application holds focus; wake word with music playing; mute during a confirmation |

## 10. Performance budget

| Stage | Target | Source |
| --- | --- | --- |
| Hotkey or wake word detected | under 100 ms | `03-command-pipeline.md` §7 |
| Silence to capture close | 800 ms | `02-architecture.md` §4 |
| Capture cap | 30 s | `02-architecture.md` §4 |

## 11. Evaluation commands

Activation carries no command of its own, so these exercise the trigger that
precedes a command. The trigger is recorded; the assertion is on the route.

| Text | Language | Route | Expected tool calls |
| --- | --- | --- | --- |
| hey scout | en-IN | rule | none — opens a capture |
| scout are you there | en-IN | llm | none |
| stop listening | en-IN | rule | `mic.mute` |
| mute the mic | en-IN | rule | `mic.mute` |
| unmute | en-IN | rule | `mic.mute` |
| cancel | en-IN | rule | none — cancels the turn |
| mic band karo | hinglish | rule | `mic.mute` |
| sun raha hai kya | hinglish | llm | none |
| ruk ja | hinglish | rule | none — cancels the turn |
| mic chalu karo | hinglish | rule | `mic.mute` |
| bas karo sunna | hinglish | rule | `mic.mute` |

## 12. Open questions

- The design spec does not say whether the wake word stays armed while a command
  is being handled. This spec assumes it does not: one capture at a time.
- **Silence before any speech.** 0.8 s of silence ends a capture, but a user who
  presses the hotkey and then thinks for a second has not finished speaking. The
  spec does not cover that case. T1.2 decided it: the 0.8 s timer starts at the
  first speech, and a separate, longer patience (4 s, `no_speech_ms`) ends a
  capture in which nothing was ever said.
- **The bundled phrase.** The design spec names a custom "Hey Scout" model,
  which has to be trained before it exists. T1.33 built the trainer --
  `scripts/train_wake_word.py`, synthetic speech from Scout's own Piper voice,
  balanced against the confusable negatives ("hey scott", "boy scout") -- and
  the slot: `wake_word = "bundled"` resolves to `hey_scout.onnx` when the
  models folder has it and to openWakeWord's "Hey Jarvis" when it does not,
  logging which. The model file itself is built, not fetched, so it is not in
  `models.toml`: there is no URL and no digest for the fetcher to check, and
  what vouches for it is the script that made it, which is in the repository
  and reproducible from a seed. Shipping the trained file in the installer is
  T2.46. Until then Scout does not claim to answer to "Hey Scout".
- ~~**Applying a changed phrase.**~~ Settled in T3.36: another phrase loads another
  model while Scout runs.
- **The tray** still starts from its own idea of what is on. The core now says what is
  so; showing it belongs to the new interface (T3.33).
- **A command said in one breath with the phrase** loses its first word, because the
  recording opens after the phrase was recognised. Not measured with a voice yet.
- No second hotkey is specified for dictation (F5). The command box uses
  `Ctrl+Space` (F3), so dictation currently needs a spoken route.
- Whether a failed hotkey registration (another application owns the
  combination) should fall back to a second default, or only report the clash,
  is undecided.
