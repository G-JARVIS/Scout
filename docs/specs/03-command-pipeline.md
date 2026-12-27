# 03 — Command pipeline

Derived from `docs/design/scout-design-spec.md` (End-to-end command workflow;
Latency budget).

Every request takes one of three routes — **dictation**, the **rule router**, or
the **AI brain**. Every action, from any route, passes the **Guard** before it
runs.

> *Figure (design spec): command workflow · 3 routes, 1 Guard.* Dictation ends
> after typing; known commands skip the AI but not the Guard; the Brain loops
> until the task is done or hits 8 steps.

## 1. Stages

| # | Stage | Rule |
| --- | --- | --- |
| 1 | Trigger | The hotkey is held, the wake word is heard on the device, or the user types in the command box. **Nothing is recorded before a trigger.** |
| 2 | Capture | Audio is recorded until the hotkey is released or **0.8 s of silence** (VAD). Hard limit **30 s**. |
| 3 | Transcribe | Speech-to-text runs on the device by default; cloud is opt-in. **The audio is discarded right after.** |
| 4 | Dictation route | In dictation mode the text is cleaned up and typed into the focused window. Done. |
| 5 | Rule route | Known commands are matched by patterns and aliases. A match at **confidence ≥ 0.85** goes straight to the tool, **no AI call**. |
| 6 | Brain route | Everything else goes to the LLM. If the request is unclear, Scout asks **one** question and keeps the session open. |
| 7 | Guard | Every tool call is checked: plugin permission, risk tier, untrusted content. |
| 8 | Execute | The plugin runs with a **10 s timeout** and returns a result plus undo data when the action is reversible. |
| 9 | Loop | The result goes back to the LLM for the next step. **8 steps**, **60 s** per request, stop after **two failures**. |
| 10 | Respond | A short spoken reply and text; the orb returns to idle; the action log updates. |
| 11 | Suggest | Optionally one next step. **Silence counts as no.** |
| 12 | Record | Command, actions, outcome and timings are saved locally. A memory is saved **only** when the user says "remember" or approves a proposed one. |

## 2. Routes

### Dictation route (F5)

Transcript → clean-up (fillers removed, punctuation added, optional
Hinglish-to-English) → typed into the focused window. No LLM brain, no loop. The
typing itself is a T1 action and still passes the Guard.

### Rule route

Pattern and alias matching over the phrases declared in plugin manifests. A match
at confidence 0.85 or more calls the tool directly — no AI call, no tokens, under
20 ms. Below 0.85 the request falls through to the brain route.

A `{slot}` in a phrase holds a **name**, not a sentence: four words unless the
parameter declares `maxWords` (a search query or a song title does), and never a
word that points at a thing instead of naming it — *where, which, that, jo,
jahan, wala, it, woh* and the rest of that list. Words past the limit are
charged like any other word nobody accounted for, so a long sentence falls below
the floor on its own; a pointing word is no match at all. Without this, "open
{name}" took "open the site where I practise coding problems" at confidence 1.0,
because the slot ate the sentence and left nothing for the penalty to charge
for (T2.35).

A phrase may also carry the argument its wording means, rather than capturing
it: `{ say = "next song", args = { key = "next" } }`. Some wordings have the
argument in the choice of words and nowhere in the words themselves -- "next
song" is `media_key` with `key = "next"` -- and before T2.42 such a phrase
routed to its tool with no arguments at all, which the schema check then refused
a moment later. An argument may be built from a slot of its own phrase
(`query = "{city} weather"` for "{city} ka weather batao"), and a slot used only
that way is not passed to the tool. Every one of these is checked against the
tool's declared parameters when the plugin loads, so a wording that could only
ever fail is refused before it is ever said.

**Two phrases that score the same, and one of them wrote the words.** Two rules
within 0.05 of each other go to the brain -- except where the better one has
strictly fewer slots. "start work mode" matches both the mode's own trigger
phrase and `open {name}` at 1.0, because the slot swallows "work mode" and
leaves no word unaccounted for; nothing in the scoring can separate them, and
what does is that one phrase was written for exactly these words while the other
is a template that happens to fit (T2.42). Same number of slots at the same
confidence is still a real tie and still goes to the brain.

### Brain route

The LLM is given, and only:

- system rules, with one line on whether light humour is wanted (never about a
  failure),
- the active window title,
- the current mode,
- the top 5 relevant memories, in a message of their own and never among the
  system rules (ADR 0011),
- the last 6 turns,
- only the tools allowed in this mode.

No secrets or keys are ever in the prompt.

## 3. Guard decision

Checked for every tool call, on every route:

1. Does the plugin hold the permission the tool needs?
2. What is the tool's risk tier?
3. Did this turn involve untrusted content (screen, clipboard, web, file)?

| Tier | Outcome |
| --- | --- |
| T0, T1 | Runs |
| T2 | Voice "yes" or a click |
| T3 | Click or typed confirmation |
| T4 | Refused |

Any T2+ action in a turn that involved untrusted content **always** needs
confirmation, and so does a tool of any tier that declares `outside_effect`
(ADR 0010). A `remember` in such a turn is refused and proposed to the user
instead (ADR 0011). Full model in `04-security-privacy.md`.

## 4. Agent loop limits

| Limit | Value |
| --- | --- |
| Steps per request | 8 |
| Tool calls per request | 8 — one answer from the model is one step, however many calls it holds |
| Size of one model reply | 2,000,000 characters |
| Wall clock per request | 60 s, a reply still arriving included. The wait for a confirmation is not counted, and the clock starts again after the answer |
| Consecutive failures before stopping | 2 |
| Plugin execution timeout | 10 s |
| Capture limit | 30 s |
| Silence before capture ends | 0.8 s |
| Rule-route confidence threshold | 0.85 |

There is no shell tool, and no action happens without a user request.

## 5. Cancellation

The user can cancel at any point with **Esc** or by saying **"stop"**.

## 6. Orb states

`idle` → `listening` → `transcribing` → `thinking` → `confirming` (waiting for
confirmation) → `acting` → `speaking` → `idle`.

The orb state is pushed to the shell as `state.changed` (see
`05-ipc-protocol.md`).

## 7. Latency budget

Reference laptop: Core i5, 8 GB RAM, no GPU.

| Stage | Target |
| --- | --- |
| Hotkey or wake word detected | under 100 ms |
| Transcription of a 5 s command | 500 to 900 ms |
| Rule router | under 20 ms |
| LLM first token (fast cloud model) | 300 to 800 ms |
| Tool execution | under 300 ms |
| First spoken audio | under 300 ms |
| Simple command, end to end | about 1.2 s |
| Complex command, to first spoken word | under 4 s |

Measured per stage and tracked per release — see `07-quality.md`.

`commands.total_ms` is the **whole turn**, wall clock, on every route: the
model's calls, the tools, the wait for a confirmation and the reply, not only
the stages something happened to wrap. The wait for the user's answer is also
recorded as its own stage, `confirm`, so a report can subtract it; it is the one
part of a turn that is not Scout being slow, and it has no budget (T2.36).

## 8. What is recorded

Per request: the command (`commands` row with route, intent, status, `stt_ms`,
`total_ms`) and one `actions` row per tool call, with masked arguments, risk tier,
confirmation kind, status and undo data. Schema in `06-data-model.md`.

## Open questions

- A tool that passes the 10 s timeout is given up on by the loop but is **not** stopped: a plugin's own call may still be running, and nothing in the spec says what should happen to it. In v0.1 it is left to finish and its result discarded (T1.18).
- The wake word and the hotkey can both fire; the spec does not define what happens if a trigger arrives while a request is already in flight (queue, ignore, or cancel and restart?).
- ~~"Confidence of 0.85 or more" — the spec does not define how router confidence is computed or normalised across pattern and alias matches.~~ **Answered in ADR 0008** (T1.12): the similarity of the words the phrase fixed, less 0.12 for every word nobody accounted for; two rules within 0.05 of each other go to the brain instead, unless the better one has strictly fewer slots (T2.42).
- `F2-speech-to-text.md` §11 expects "what's the time" to take the **rule** route and call **no tool**. Nothing in F1 to F9 declares a tool that answers it, and a rule names a plugin and a tool, so there is currently nothing for that row to route to. Either a plugin declares a clock tool or the rule route needs a reply-only kind of rule. Not invented either way (T1.12).
- Clean-up in the dictation route ("removes fillers, adds punctuation, optional Hinglish-to-English") is not specified as local or LLM-assisted. If it calls the LLM, the dictation route is not AI-free.
- ~~The 60 s per-request budget and the 10 s plugin timeout can collide with a T2/T3 confirmation wait. Does the clock pause while waiting for the user?~~ **Answered:** the limit does not run while Scout waits, and starts again after the answer. What is **recorded** does include the wait (T2.36): `commands.total_ms` is the whole turn including the wait, because a turn is what the user lived through; the wait is recorded separately as the `confirm` stage so that a latency report can take it out. The confirmation's own 60 s timeout already bounds it.
- ~~"Stops after two failures" — whether two failures of the same tool or two failures anywhere in the loop is not stated.~~ **Answered in T1.18:** two failures anywhere in the request. A model that cannot get one tool to work usually tries a different tool next, so counting per tool would let a turn fail five times before stopping, and three failures in a row costs the same latency either way.
- Partial transcripts are shown in the UI (`transcript.partial`) but the spec does not say whether local speech-to-text streams or only returns a final result.
- Nothing defines behaviour when the active window changes between transcription and typing in the dictation route.
- No defined behaviour for a T2+ confirmation that the user never answers (timeout? treated as no, like a suggestion?).
