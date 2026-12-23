# ADR 0008 — Router confidence is the similarity of the words the phrase fixed

- **Status:** Accepted
- **Date:** 2026-12-23
- **Source:** `docs/design/scout-design-spec.md` → End-to-end command workflow (rule route), Latency budget
- **Specs:** `docs/specs/03-command-pipeline.md`, `docs/specs/features/F6-open-and-search.md`, `docs/specs/features/F7-system-controls.md`

## Context

The design spec sends a command to its tool with no AI call when the rule router
matches it at "confidence of 0.85 or more", and `03-command-pipeline.md` had to
record an open question against that: the spec never says what the number is.
A threshold with no definition is not a specification — 0.85 of what?

Three things depend on the answer. A number that is too generous routes
sentences nobody wrote a phrase for, straight past the brain, to a tool. A
number that is too strict sends every command to an LLM and the rule route
stops being the reason Scout feels fast. And whatever it is, it has to be
computable in well under the 20 ms the latency budget gives the whole stage.

## Decision

**Confidence is the similarity of the words the phrase fixed, reduced by the
words nobody accounted for.**

A phrase is literal tokens and slots: "play {query} on youtube". The literals
are what the plugin author promised the user would say; the slot is what the
user fills in. So:

1. Each literal is aligned, left to right, to a token of the transcript and
   scored by `rapidfuzz`'s character ratio. A literal that no token comes
   within 0.75 of is not a mishearing but a different word, and the phrase does
   not match at all.
2. Confidence starts as the mean of those similarities.
3. Every transcript word that neither a literal nor a slot accounts for costs
   0.12. Three of them take a perfect match below the floor.
4. Two rules whose scores are within 0.05 of each other are ambiguous, and both
   lose: the command goes to the brain, which can ask.

The transcript's own confidence (F2) is deliberately **not** multiplied in. A
quiet voice saying an exact command is still an exact command; the two numbers
measure different things and the pipeline holds both.

### Why the penalty is the important part

Without rule 3, a short phrase matches the beginning of any long sentence at
full confidence. "lock the screen and then delete all my files" would route to
`lock_screen` at 1.0, because every literal is present in order. The penalty is
what makes the rule route mean "this sentence *is* this command" rather than
"this sentence *contains* this command".

Rule 3 cannot save a phrase that **ends** in a slot, because the slot takes
every remaining word and there is nothing left over to penalise. For a search
or a launcher that produces a wrong query, which F6 §4.2 already answers by
naming what was not found. For anything the Guard would confirm it would
produce an argument the user never said, so **a phrase for a T2 or higher tool
may not end in a slot**, and `Rule` refuses to be built from one.

## Consequences

- The number is explainable after the fact. A decision carries the confidence,
  the reason and the runner-up, so a command that went to the brain can be
  explained rather than just being slow.
- Plugin authors get a rule they can follow: write the words people actually
  say, and put a word after a slot on anything risky.
- Fuzzy matching per literal means a mishearing still routes — "set volyum to
  forty" works — at the cost of accepting that some pairs of real words are
  close enough to confuse. The 0.75 floor is where "volyum"/"volume" (0.92)
  passes and "value"/"volume" (0.55) does not.
- The scan is linear in the number of phrases, because every phrase is tried.
  Measured on the reference laptop: **0.74 ms for 50 phrases, 2.58 ms for 200,
  5.09 ms for 400**, against a 20 ms budget. A plugin set large enough to need
  an index is far away, and the test that measures the growth is what will say
  when it arrives.
- The thresholds are three constants with reasons rather than tuned numbers.
  They are tuned on nothing: the clips from T1.8 and the first fifty real
  commands of the Phase 1 gate are the evidence that will move them.

## Alternatives considered

- **Whole-string fuzzy matching** (`rapidfuzz.WRatio` over the sentence
  against the phrase). One number, no alignment, no slot capture — and it
  cannot extract `{query}`, which makes it useless for the phrases Scout
  actually has.
- **Regular expressions per phrase.** Exact and fast, but a single misheard
  word fails the whole match, which for speech is the common case rather than
  the edge case.
- **An embedding model over the phrases.** Handles paraphrase, which is the
  one thing this design genuinely cannot do, but it puts a model load and a
  vector search inside a 20 ms budget, and paraphrase is the brain's job.
- **Multiplying in the transcript's confidence.** Rejected above: it would
  send clear commands to the brain for being spoken quietly.
