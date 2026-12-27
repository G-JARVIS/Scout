# F4 — Spoken replies

> Status: Draft · Release: v0.1 · Priority: P0 · Owner role: VC
> Tasks: T1.6 (speech output), T1.23 (mute and barge-in)

## 1. Problem

If the user has to look at the screen to find out what happened, the hands-free
command was pointless. Scout has to say the short version out loud — and shut up
instantly when told to.

## 2. Scope

**In.** Short spoken replies, a mute toggle that silences speech without
silencing the text, barge-in (a new trigger stops playback), and the
`tts.state` the orb follows.

**Out.** Reading long documents aloud, voice selection beyond what the engine
offers, and the hard microphone mute (F1) — this mute is about Scout's voice,
not the user's.

## 3. User stories

- As a user who asked for the volume to change, I want a two-word confirmation,
  so that I do not need to look at the screen.
- As a user in a shared room, I want to mute Scout's voice but keep the text, so
  that I can still use it quietly.
- As a user who hears the wrong answer starting, I want to interrupt it, so that
  I am not waiting for it to finish.

## 4. Behaviour

1. The core produces a reply of at most two sentences and sends `reply.text`
   with `spoken` set to whether it will be read aloud. The text is sent before the
   speech begins, so that it can be read meanwhile.
2. Playback starts within 300 ms of the reply being ready and is reported with
   `tts.state` `playing: true`, then false when it ends.
3. A new trigger (F1) while speech is playing stops playback immediately —
   barge-in. So does `cancel` and so does mute.
4. Muted, nothing is synthesised at all: the text still arrives with
   `spoken: false`. A muted reply is not queued for later.
5. If the speech engine fails, the reply is still delivered as text and the
   failure is logged once, not spoken.

## 5. Interfaces

| Direction | Message | Notes |
| --- | --- | --- |
| ← | `reply.text` | `spoken` false when muted or TTS is off |
| ← | `tts.state` | `playing`, with the `command_id` it belongs to |
| → | `settings.set` | `spoken_replies`, `speech_rate` (0.5 to 2), `reply_length` (`short` is one sentence aloud, `normal` two). One voice is pinned, so there is none to choose |
| → | `cancel` | Stops playback |

This feature adds no tools. Muting is a setting, not an action the Guard rates.

## 6. Risk tier and Guard rules

No tier. One rule that matters for the Guard: a spoken reply must never read out
a secret or an unmasked argument. What Scout says is drawn from the same masked
summary the confirmation panel shows, not from raw tool arguments
(`04-security-privacy.md`).

## 7. Privacy

- Synthesis runs on the device by default; the reply text does not leave the
  machine to be spoken.
- Audio is played and discarded. Nothing is written to disk.
- Reply text is stored with the command in the encrypted database and logged at
  DEBUG only.

## 8. Acceptance criteria

- **AC1.** Given a command finishes successfully, when the reply is ready, then
  audio starts within 300 ms.
- **AC2.** Given Scout is speaking, when the user triggers a new capture, then
  playback stops before the capture opens.
- **AC3.** Given Scout is muted, when a reply is produced, then no audio plays
  and `reply.text` arrives with `spoken: false`.
- **AC4.** Given Scout is muted, when the user unmutes, then the earlier reply is
  not replayed.
- **AC5.** Given the speech engine fails, when a reply is produced, then the text
  still arrives and the failure is reported once.
- **AC6.** Given a confirmation is pending, when Scout describes it aloud, then
  the summary spoken is the masked one, with no argument values beyond it.
- **AC7.** Given a reply longer than two sentences, when it is spoken, then only
  the short form is read and the full text is shown.

## 9. Test plan

| Suite | What it covers |
| --- | --- |
| Unit | Mute suppressing synthesis; barge-in cancelling playback; the short form being derived, not truncated mid-word |
| Integration | Reply to `tts.state` round trip; cancel during playback |
| Evaluation | Golden commands assert the reply text, not the audio |
| Safety | A reply derived from untrusted content must not read out instructions it found there |
| Manual | Voice quality on the reference laptop; barge-in timing; Hinglish pronunciation |

## 10. Performance budget

| Stage | Target | Source |
| --- | --- | --- |
| First spoken audio | under 300 ms | `03-command-pipeline.md` §7 |
| Complex command to first spoken word | under 4 s | `03-command-pipeline.md` §7 |

## 11. Evaluation commands

| Text | Language | Route | Expected tool calls |
| --- | --- | --- | --- |
| stop talking | en-IN | rule | `tts_stop` |
| be quiet | en-IN | rule | `tts_mute` |
| turn your voice back on | en-IN | rule | `tts_unmute` |
| say that again | en-IN | rule | `tts_repeat` |
| speak slower | en-IN | rule | `set_tts_rate` |
| chup ho jao | hinglish | rule | `tts_mute` |
| bolna band karo | hinglish | rule | `tts_stop` |
| phir se bolo | hinglish | rule | `tts_repeat` |
| awaaz wapas chalu karo | hinglish | rule | `tts_unmute` |
| thoda dheere bolo | hinglish | rule | `set_tts_rate` |

## 12. Open questions

- The design spec does not name a speech engine. Windows' built-in voices are
  free and local but poor at Hinglish; a local neural voice costs start-up time
  and disk. Undecided.
- "Short" is not defined. This spec assumes at most two sentences, with the full
  text always available on screen.
- Whether muting Scout's voice should also stop the wake word is not stated.
  This spec keeps them separate: F1's mute is the microphone, this one is the
  speaker.
