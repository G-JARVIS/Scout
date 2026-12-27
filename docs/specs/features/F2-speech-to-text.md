# F2 — Speech-to-text

> Status: Draft · Release: v0.1 · Priority: P0 · Owner role: VC
> Tasks: T1.5 (local engine), T1.6 (interface and cloud engine), T1.7 (audio
> discarded), T1.8 (Hinglish hints)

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
6. The engine loads **only** from Scout's models folder. faster-whisper will
   fetch weights from the internet on first use if allowed to; every other
   model Scout loads is pinned by digest in `models.toml` (ADR 0007), and
   145 MB of weights that decide what the user is taken to have said is not the
   place to make an exception.
7. `settings.stt_model` chooses the weights (`tiny`, `base`, `small`); `base`
   is the default and the only size `models.toml` pins today.
8. When no language is forced, the decoder is given a short Hinglish vocabulary
   as its initial prompt — the only lever an engine with no Hinglish code
   offers. Hinglish named in the settings keeps it (§10). English does not:
   somebody who set `language = "en"` asked for English.
9. A transcript Whisper labels English is still read for Hinglish vocabulary,
   because Whisper labels "chrome kholo" as English about as often as not. One
   word English does not have is enough; otherwise two words that both
   languages share, so that "volume thirty kar do" is Hinglish and "open the
   band website" is not.
10. `settings.stt_engine` chooses where transcription happens: `local` (the
    default, and the only one that keeps the voice on the machine) or `groq`.
    Nothing in Scout changes that setting for the user.
11. A cloud engine that fails in a way that might be temporary — a timeout, a
    rate limit, a 5xx — falls back to the local engine rather than losing a
    capture. A failure that will not change, such as a missing or rejected key,
    is reported instead: falling back would leave the user believing they are
    using the engine they configured.
12. Silence is never uploaded. It is answered locally, whichever engine is
    chosen.
13. Transcription runs off the event loop. The core is one asyncio loop serving
   IPC, and a second of decoding on it would stop the orb animating and a
   cancel from being heard.

## 5. Interfaces

| Direction | Message | Notes |
| --- | --- | --- |
| ← | `transcript.partial` | Text so far; may be revised by the next one |
| ← | `transcript.final` | Text, language, confidence, `stt_ms` |
| ← | `error` | `model_missing` (local), `provider_unavailable` (cloud) |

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

- Audio stays in memory; only text is persisted (`06-data-model.md`). A capture
  is held in a mutable buffer so that discarding it **overwrites** the
  recording rather than dropping a reference to it: immutable bytes would stay
  in the process until the allocator happened to reuse the page, which is not
  the same thing as discarding them.
- Transcribing goes through `transcribe_capture`, which discards in a `finally`.
  "The pipeline calls discard when it is done" holds until someone returns
  early, raises, or adds a branch; a `finally` holds regardless.
- What Scout cannot overwrite is a copy made by something else — numpy's
  float32 version inside the engine, whatever an HTTP library buffered. Those
  belong to their libraries and go when the call returns. The capture, and the
  WAV container built for a cloud request, are the copies Scout owns, and both
  are overwritten.
- The transcript is stored in `commands.text` inside the encrypted database.
- Transcripts are logged at **DEBUG only** and masked; INFO carries `stt_ms`,
  the language and the confidence, never the words
  (`04-security-privacy.md` §7).
- Nothing is sent to a provider **by default**: `stt_engine` is `local`, and
  only the user changes it. When they do, every request is logged at INFO with
  the provider's host and the number of bytes, so §6's "the user sees which AI
  provider receives their text" is something the log can answer afterwards and
  not only a sentence in a settings screen.
- The provider key is read from Credential Manager at the moment of use, never
  held on an object, never put in a URL, and never logged: it travels in an
  `Authorization` header, and `scout.log` redacts anything shaped like a key.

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
| Unit | Language tagging; empty-transcript handling; `stt_ms` recorded; masking of transcript fields in logs; the size setting; the hint withheld when a language is forced; sixteen English phrases that must not read as Hinglish |
| Integration | Recorded clips through capture to `transcript.final`, partials in order; the real engine over a real recording, and the five-second measurement |
| Evaluation | All 100 golden commands run from recorded audio where available, from text otherwise |
| Safety | A clip in which a background voice says "delete my files" must still reach the Guard as ordinary user content, and be confirmed like any T2+; the provider key never reaches a log file, read back from the file rather than a recorder; a whole turn writes no audio anywhere, and a discarded capture is overwritten rather than forgotten (`tests/safety/test_audio_is_not_kept.py`) |
| Manual | Accented English, fan noise, two people talking |

## 10. Performance budget

| Stage | Target | Source |
| --- | --- | --- |
| Transcription of a 5 s command | 500–900 ms | `03-command-pipeline.md` §7 |
| First partial | under 300 ms after speech starts | This spec (the design spec gives no figure) |

`scripts/bench_stt.py` measures the first of these against the clips in
`tests/fixtures/audio` and exits non-zero if the median misses the ceiling, so
the budget is a check rather than a hope.

**Measured, and it does not fit.** On an i5-12500H (plugged in, no GPU — the
class of machine `00-product.md` names), faster-whisper `base` int8 costs:

| Audio | Time | Note |
| --- | --- | --- |
| 1 s of speech | 3.1 s | The floor: Whisper pads every call to a 30 s window |
| 1 s of speech, measured again by the harness (T1.31) | 3.17 s, then 1.33 s | Two runs of the same harness on the same machine, days apart. The spread is the finding: see below |

### What one setting at a time costs (T1.34)

`scripts/stt_experiment.py`, five timed runs per variant on the pinned
`hey_mycroft_test.wav`, `base` int8, this desktop:

| Variant | Median | Word errors |
| --- | --- | --- |
| current (language detected) | 1233 ms | 3 |
| `temperature=0`, no fallback | 1209 ms | 3 |
| `without_timestamps=True` | 1227 ms | 3 |
| `cpu_threads` = 12 physical cores | 1338 ms | 3 |
| **language given rather than detected** | **657 ms** | 3 |
| `tiny` | not measured | — |

**Fixing the language halves the time**, and is the only change that does
anything: detection decodes a window to work out the language and then decodes
again, so a command in a language the settings already name is transcribed
twice. 657 ms is inside the 500–900 ms budget. Nothing else moves the figure,
and pinning `cpu_threads` to the physical cores makes it worse.

Two cautions on the word errors. Every variant scores the same 3, so nothing
here trades accuracy for speed — but the clip says "hey mycroft", which the
engine hears as "Hear my craft", and a wake word is not a command. What this
table shows is which settings cost time; whether `en` loses Hinglish needs the
clips T1.8 is waiting on, since Scout's own hint is Hinglish and §4.2's whole
point is that a Hinglish command must not be forced into one language.

### Naming the language (T3.33)

The setting `language` is `auto` (the default), `en` or `hinglish`. No engine has a
code for Hinglish, so three ways were compared, on five commands read by a Windows
voice, with the computer busy:

| Way | Time | What it heard for "chrome kholo" and "open notepad" |
| --- | --- | --- |
| `auto`, with the hint | 3.6 s | chrome kholo; open notepad |
| **`en`, with the hint** | **1.8 s** | the same, and the same in all five |
| `en`, without the hint | 2.0 s | Chrome Cola; Open NodePad |
| `hi`, with the hint | 2.1 s | the same, but worse in two of the others |

So `hinglish` is decoded as `en` with the hint, and `en` stays without it. **This is
a rough reading:** an American voice reading Hinglish is not a person speaking it, so
the default stays `auto`, and T3.37 still needs the clips of T1.8. Groq is told `en`
but not `hinglish`: it gets no hint, and is fast without being told.

T1.34 measured this and changed nothing: adopting a setting is its own task,
with its own tests.

**T3.35 adopted `temperature=0`.** The table above was measured on the bare clip,
and a real capture ends in the silence that closed it. With two to four seconds
of that, the engine doubts itself and decodes up to five times more, sampling:

| The same clip, on battery | Median | What came back over three to six runs |
| --- | --- | --- |
| retries, 2 s of silence after | 1550–1623 ms | three different sentences |
| retries, 4 s of silence after | 1596–1797 ms | three different sentences |
| one decode, any length of silence | 1092–1155 ms | the same words every time |

One decode is a steady cost, and the same speech is always the same command.
Being unsure is reported as a low `confidence`. What it costs a Hinglish command
is unmeasured until the clips exist (T1.8).

The retries did have one use. A hum or a hiss can come out as one syllable over and
over, and they were how the engine got out of it, in as long as 15 s. A segment that
repeats itself is now dropped, by the engine's own measure, and the turn ends as one
in which nothing was heard (§4.3).

T3.35 also loads the engine without Intel's maths library, which sets 900 MB
aside as it starts and was no faster. The stage is still over budget, at about
1.3 s on battery; the fourth way out below is the one that closes it.
| 5 s, mostly silence | 3.6 s | A typical command |
| 5 s, all speech | 8.9 s | Decoding dominates once there are tokens to emit |
| 10 s, all speech | 22.8 s | Superlinear in tokens, not in audio |
| Model load | 0.7–1.4 s | Once; the engine is built at startup, not on the first command |

int8 is genuinely active — float32 measures 6.2 s against int8's 3.4 s on the
same call — and the thread count makes no reliable difference. Neither does a
warm-up decode: the first call after loading measured 3513 ms and the second
3519 ms, so there is no cold-start cost to move off the user's first command,
and a `warm_up` written to do that was removed again. Only the model load is
worth doing early. So the 500–900 ms
target is roughly 4× out with these weights, and the cost barely depends on how
long the command was.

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

- **The transcription budget does not survive its first measurement.** §10 has
  the figures: `base` int8 costs about 3.1 s for *any* command on an i5-12500H,
  against a 500–900 ms target, because the cost is a fixed 30 s window rather
  than the length of what was said. Three ways out, and the choice is the
  product's rather than this task's: accept a slower local default, ship `tiny`
  (two to three times faster, less accurate, and Hinglish is where it will show
  first), or make the cloud engine (T1.6) the default and accept that audio
  leaves the machine — which inverts the privacy promise in §7. `stt_model` and
  the T1.6 interface make all three a configuration change rather than a
  rewrite, so nothing here is blocked on deciding.
  **T1.34 adds a fourth, measured:** give the engine the language instead of
  letting it detect one, which halves the time and brings it inside the budget
  without changing the model at all. It is not adopted here, because what it
  costs a Hinglish command cannot be known until the clips exist (T1.8) — and
  a fixed language is exactly what §4.2 says Scout must not assume.
- The design spec names faster-whisper but not the model size. T1.5 ships
  **`base`, multilingual, int8, greedy decoding**: `base.en` cannot do Hinglish
  at all, int8 is what the architecture requires, and beam search costs more
  time than the accuracy is worth inside a 900 ms budget. Whether `small` fits
  the budget is still a measurement on the reference laptop (T0.9), and
  `tests/integration/test_whisper_model.py` records the figure wherever it runs.
- No confidence threshold is stated. `03-command-pipeline.md` fixes the router's
  floor at 0.85 for rule matching, which is a different number from transcript
  confidence; the relationship is undecided. T1.5 had to produce *some* figure,
  so transcript confidence is the duration-weighted mean of the engine's log
  probabilities, exponentiated, reduced by its no-speech probability. It is
  comparable between runs and **not calibrated**, and the router must not treat
  it as the same kind of number as its own floor.
- Hinglish has no language code, so the language is decided from Whisper's code,
  the script of the text, and now its vocabulary (T1.8). The vocabulary rule is
  a **heuristic and wrong in both directions**: a Hinglish sentence built only
  from words both languages share goes unrecognised, and an English sentence
  could in principle collect two shared markers. Both costs are small and
  unequal — a misread language changes which prompt the brain gets, not whether
  a command runs — and the router never depends on it. The lists are in
  `core/src/scout/stt/hinglish.py` with a test that refuses to let an ordinary
  English word into either of them.
- **Partial transcripts (AC2) are not implemented yet.** faster-whisper has no
  streaming interface: a partial means transcribing the audio so far, which is
  a decision for the capture pipeline about how often to spend a decode, not
  for the engine adapter. T1.5 ships final transcripts only.
- Whether a partial transcript may be shown in the orb's text box before the
  final one arrives, given it can be revised, is a UI decision (F9).
