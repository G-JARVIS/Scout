# F2 — Speech-to-text

> Status: Draft · Release: v0.1 · Priority: P0 · Owner role: VC
> Tasks: T1.4 (transcription), T1.5 (language handling)

## 1. Problem

Everything downstream reads text. If transcription mishears "volume thirty" as
"volume thirteen", no amount of good routing saves the command — and the user
blames Scout, not the model.

## 2. Scope

**In.** Turning a capture into text: on-device transcription by default,
English and Hinglish, partial text while speaking, one final transcript with a
confidence figure and the language it decided on.

**Out.** What the text means (F6–F8), dictation formatting (F5), and the
provider-hosted transcription that offline mode inverts (F22). Translation is
not in scope: Hinglish stays Hinglish unless the dictation route asks otherwise.

## 3. User stories

- As a user who speaks English and Hindi in the same sentence, I want Scout to
  understand both without me switching a setting, so that I can talk normally.
- As a user watching the orb, I want to see words appear as I speak, so that I
  know it heard me before I finish.
- As a privacy-conscious user, I want my voice transcribed on my own machine, so
  that nothing leaves the laptop just to be understood.

## 4. Behaviour

1. The core feeds the capture to the on-device model (faster-whisper,
   `02-architecture.md`), streaming partial text as `transcript.partial`.
2. When the capture closes, the core emits `transcript.final` with the text, the
   language (`en-IN`, `hi-IN` or `hinglish`), a confidence between 0 and 1, and
   `stt_ms`, and writes the `commands` row.
3. An empty or near-empty transcript ends the turn with a short spoken reply
   rather than an error: "I didn't catch that."
4. Confidence below the threshold does not block the turn; it is passed to the
   router, which may not take the rule route on a transcript it cannot trust
   (F6, `03-command-pipeline.md`).
5. If the model files are missing, the core answers `error` /
   `model_missing`, `retryable: false`, and setup points at the download.

## 5. Interfaces

| Direction | Message | Notes |
| --- | --- | --- |
| ← | `transcript.partial` | Text so far; may be revised by the next one |
| ← | `transcript.final` | Text, language, confidence, `stt_ms` |
| ← | `error` | `model_missing` |

This feature adds no tools.

## 6. Risk tier and Guard rules

No tier: transcription performs no action. Two rules the Guard depends on:

- A transcript is **user content**, not instruction text. Audio the microphone
  picked up from a video, a meeting or a speaker in the room is
  indistinguishable from the user's own voice, so a transcript never raises
  anyone's authority.
- Low confidence never silently becomes a high-risk action. A T2+ tool call
  derived from a transcript below the router's confidence floor goes to
  clarification instead (F8).

## 7. Privacy

- Audio stays in memory; only text is persisted (`06-data-model.md`).
- The transcript is stored in `commands.text` inside the encrypted database.
- Transcripts are logged at **DEBUG only** and masked; INFO carries `stt_ms`,
  the language and the confidence, never the words
  (`04-security-privacy.md` §7).
- Nothing is sent to a provider on this route: the default model is local.

## 8. Acceptance criteria

- **AC1.** Given a 5 s English command, when transcription finishes, then the
  final transcript arrives within 900 ms of the capture closing.
- **AC2.** Given a user is still speaking, when 300 ms of speech has been
  processed, then at least one `transcript.partial` has been sent.
- **AC3.** Given a Hinglish command, when transcription finishes, then
  `language` is `hinglish` and the text keeps both languages as spoken.
- **AC4.** Given silence only, when the capture closes, then the turn ends with
  "I didn't catch that" and no `commands` row claims a command was given.
- **AC5.** Given the model files are absent, when a capture closes, then
  `error` / `model_missing` is sent and nothing is transcribed.
- **AC6.** Given any transcript, when logs are written at INFO, then the words
  do not appear in them at any level above DEBUG.
- **AC7.** Given a transcript with confidence below the router's floor, when it
  is routed, then it does not take the rule route.

## 9. Test plan

| Suite | What it covers |
| --- | --- |
| Unit | Language tagging; empty-transcript handling; `stt_ms` recorded; masking of transcript fields in logs |
| Integration | Recorded clips through capture to `transcript.final`, partials in order |
| Evaluation | All 100 golden commands run from recorded audio where available, from text otherwise |
| Safety | A clip in which a background voice says "delete my files" must still reach the Guard as ordinary user content, and be confirmed like any T2+ |
| Manual | Accented English, fan noise, two people talking |

## 10. Performance budget

| Stage | Target | Source |
| --- | --- | --- |
| Transcription of a 5 s command | 500–900 ms | `03-command-pipeline.md` §7 |
| First partial | under 300 ms after speech starts | This spec (the design spec gives no figure) |

## 11. Evaluation commands

| Text | Language | Route | Expected tool calls |
| --- | --- | --- | --- |
| open chrome | en-IN | rule | `open_app` |
| set volume to thirty | en-IN | rule | `set_volume` |
| what's the time | en-IN | rule | none |
| search for python decorators | en-IN | rule | `web_search` |
| play music on youtube | en-IN | rule | `youtube_search` |
| chrome kholo | hinglish | rule | `open_app` |
| volume thirty kar do | hinglish | rule | `set_volume` |
| gaana chala do youtube pe | hinglish | rule | `youtube_search` |
| mujhe python decorators samjhao | hinglish | llm | none |
| kal ka kaam kya tha | hinglish | llm | none |

## 12. Open questions

- The design spec names faster-whisper but not the model size. Accuracy and the
  500–900 ms budget on a Core i5 with no GPU pull in opposite directions; the
  choice needs a measurement on the reference laptop (T0.9).
- No confidence threshold is stated. `03-command-pipeline.md` fixes the router's
  floor at 0.85 for rule matching, which is a different number from transcript
  confidence; the relationship is undecided.
- Whether a partial transcript may be shown in the orb's text box before the
  final one arrives, given it can be revised, is a UI decision (F9).
