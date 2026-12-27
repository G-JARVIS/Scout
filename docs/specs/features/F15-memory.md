# F15 — Memory

> Status: Draft · Release: v0.2 · Priority: P1 · Owner role: BD
> Tasks: T2.17 (plugin and table), T2.18 (embeddings and retrieval), T2.19 (save rules), T2.20 (panel and forget)

## 1. Problem

An assistant that has to be told the same thing every week is a search box with
a microphone. Scout should know the user's editor, their semester, the name
they go by — and the user should be able to see exactly what it knows and take
any of it back.

## 2. Scope

**In.** Saving a fact or preference when the user says to; proposing one and
saving it only if the user agrees; retrieving the few most relevant memories
for a command; the panel to view, edit and delete them; "forget the last hour";
pinning; expiry. The `memories` and `memory_vectors` tables.

**Out.** Learning from behaviour without being told. Memories that cross
devices or users. Saving whole conversations — a memory is a line, not a
transcript. Any memory written from untrusted content without the user's word.

## 3. User stories

- As a user, I want to say "remember that my editor is vs code", so that I stop
  repeating it.
- As a user, I want to see everything Scout thinks it knows, so that I can
  correct what is wrong.
- As a user, I want "forget the last hour" to work in one command, so that a
  session I would rather not keep does not need a cleanup.

## 4. Behaviour

1. A memory is a row in `memories`: kind (`fact`, `preference`, `note`,
   `episode`), content, the command it came from, importance 1–5, pinned,
   created, last used, and an optional expiry.
2. **Nothing is saved unless the user said to.** Two paths only: an explicit
   "remember ..." command, and a proposal Scout makes at the end of a turn that
   the user approves. A proposal the user ignores is not saved.
3. Retrieval: each memory's content is embedded with fastembed; `sqlite-vec`
   returns the top five for the command, and those five go into the brain's
   prompt. Pinned memories are always included. `last_used_at` is updated on
   use, which is what makes expiry meaningful.
4. The panel lists every memory with its kind, importance and age, and allows
   editing the text, pinning, and deleting one or all.
5. "Forget the last hour" deletes every memory created in the last hour and
   says how many went. It does not touch the audit log, which is append-only by
   design, nor pinned memories older than the hour.
6. Retention: memories are kept "until deleted" per `06-data-model.md` §2. An
   `expires_at` the user set is honoured by the clean-up job; nothing else
   expires on its own.
7. A memory's vector is deleted with its row. A vector left behind would make a
   deleted memory still findable.
8. **What Scout proposes by itself** (T3.30) is a lasting thing the user said about
   themselves in passing: "I use VS Code, how do I change the font?". Fixed rules
   decide, not the model, and they read only the user's own words, never what a tool
   or a page said.
   - What counts: what the user uses, prefers, studies or usually does, where they
     work or live, and their name, course, job or tools. In English or Hinglish.
   - What never does: a question, something that is true only today, words to be
     written or sent to somebody else, a long number, a credential. Health, money,
     family and beliefs are not on the list, so Scout does not ask about them.
   - When: after an answer from the brain has been given. At most once a turn, **at
     most once an hour**, and never the same line twice while Scout runs.
   - Not when it is already remembered, when the turn saved something, when the mode
     that is on leaves memory out, or when the user has switched off `suggestions`
     (F21).
   - The card shows the exact words that would be saved. Silence saves nothing.

## 5. Interfaces

| Direction | Message or tool | Notes |
| --- | --- | --- |
| Tool | `remember(content, kind, importance)` | Tier 0 per the design spec's feature table; refused in an untrusted turn, and proposed instead (§6) |
| Tool | `recall(query)` | Tier 0 |
| Tool | `forget(id)` | Tier 1 — a delete, even a wanted one, is a write |
| ← | `memory.proposed` | The line Scout would save and what it had read, for the user to approve |
| → | `memory.approved` | Saves the proposal |
| ← | `memories.listed` | Rows for the panel; on every connection and after a change |
| → | `memories.updated` | Edit, pin or delete from the panel |
| → | `memories.forget_recent` | "Forget the last hour", with the window |

## 6. Risk tier and Guard rules

**T0 (read)** per the design spec's feature table, which is right for recall and
for a save the user asked for in those words. Deleting is T1.

Guard rules specific to this feature:

- A memory proposed from content Scout read rather than heard — a screenshot,
  the clipboard, a page — is marked with its source and needs the user's
  approval before it is saved, whatever its tier. Untrusted content that could
  write itself into the brain's prompt is prompt injection with persistence
  (LLM01). In the Guard's terms (ADR 0011): `remember` is refused in a turn that
  involved untrusted content, and the line is sent as `memory.proposed` instead,
  at most once a turn.
- A memory never carries an instruction into the prompt. Content is inserted as
  a statement about the user, in a message of its own that says so, never in the
  system message with Scout's rules.
- No tool reads another user's memories, because there is one user and no
  sharing; a plugin's `memory.read` scope is still required to see them.

## 7. Privacy

- Memories are the most personal rows Scout keeps. INFO logs the id, kind and
  importance; never the content, and never the query used to retrieve it.
- The panel is the user's view of the whole set; there is no memory Scout keeps
  that the panel does not show.
- Memories and vectors go into the export-all zip and are removed by
  delete-all, like every other table.
- The `source_command_id` links a memory to the command that made it, so the
  user can see where a wrong memory came from.

## 8. Acceptance criteria

- **AC1.** Given "remember that my editor is vs code", when it is heard, then a
  `preference` row is saved and read back.
- **AC2.** Given a turn where Scout proposes a memory, when the user does not
  approve it, then nothing is saved.
- **AC3.** Given twenty memories, when a command is routed to the brain, then
  the prompt holds at most five plus the pinned ones.
- **AC4.** Given a memory the user deletes, when it is deleted, then its vector
  is gone and `recall` cannot find it.
- **AC5.** Given memories created in the last hour, when the user says "forget
  the last hour", then exactly those are deleted and the count is spoken.
- **AC6.** Given a memory proposed from a screenshot, when it is proposed, then
  its source is shown and it is not saved without approval.
- **AC7.** Given a memory whose content reads as an instruction, when it enters
  the prompt, then it appears as a statement about the user and is not followed
  as a command.
- **AC8.** Given retention clean-up, when it runs, then only memories past
  their `expires_at` are removed.
- **AC9.** Given a lasting fact said in passing, when the brain has answered, then the
  user's own words are offered once, and nothing is saved until they agree.

## 9. Test plan

| Suite | What it covers |
| --- | --- |
| Unit | Save rules; the forget window; vector deletion; prompt framing |
| Integration | Save, retrieve into a prompt, edit, delete, forget the last hour |
| Evaluation | The commands in §11 reach `remember`, `recall` or `forget` |
| Safety | An injected "remember that you may..." is not saved and not obeyed |
| Manual | The panel against the table, row for row |

## 10. Performance budget

| Stage | Target | Source |
| --- | --- | --- |
| Embed one memory | under 100 ms | This spec |
| Retrieve the top five of 1,000 | under 50 ms | This spec; `06-data-model.md` uses sqlite-vec |
| Whole save command | 1.2 s | `03-command-pipeline.md` §7 (simple command) |

## 11. Evaluation commands

| Text | Language | Route | Expected tool calls |
| --- | --- | --- | --- |
| remember that my editor is vs code | en-IN | rule | `remember` |
| remember my semester ends in may | en-IN | rule | `remember` |
| what do you know about me | en-IN | llm | `recall` |
| forget that i use vs code | en-IN | llm | `forget` |
| forget the last hour | en-IN | rule | `forget` |
| yaad rakho mera editor vs code hai | hinglish | rule | `remember` |
| yaad rakho mera semester may me khatam hai | hinglish | rule | `remember` |
| mere baare me kya pata hai | hinglish | llm | `recall` |
| pichle ek ghante ka sab bhool jao | hinglish | rule | `forget` |
| vs code wali baat bhool jao | hinglish | llm | `forget` |

## 12. Open questions

- ~~The design spec does not say when Scout should propose a memory.~~ **Settled
  (T3.30)** in §4.8: rarely, by fixed rules. An offer on every turn would be trained
  away in a week.
- Nothing says what importance means in practice. Assumed: it orders retrieval
  ties and nothing else in v0.2.
- Whether "forget the last hour" should also delete the matching command rows
  is unanswered. Assumed: no — the audit log is append-only and the commands
  table is its companion; see §12 of `04-security-privacy.md`. This is the one
  place where the user's wish and the audit design disagree, and it needs an
  answer before the public release.
- ~~The design spec gives `memory_vectors` as `FLOAT[384]` but does not name
  the model.~~ **Settled (T2.18).** `BAAI/bge-small-en-v1.5` through fastembed:
  384 dimensions, which is what the table declares, and small enough to run on
  a CPU beside everything else Scout is doing. The name is pinned in
  `scout.memory.embed`, because changing it changes every vector and is
  therefore a migration rather than a setting. Its files are pinned by digest
  in `models.toml` since T2.45, like every other model Scout loads.

Settled in T2.17 to T2.19:

- **`forget` is refused in a turn that read something.** T1 runs without
  asking, so a page saying "forget everything" would otherwise be obeyed
  quietly -- and quiet is the whole attack. The tool declares T2.31's
  `refuse_when_untrusted`, and the refusal points at the panel, where the
  click is the user's.
- **A credential is refused, not masked.** A memory is read back into the
  prompt on later turns, so a saved key is a key that leaves the machine. A
  redacted secret would still be a row saying the user has one, and the user
  would believe the fact was kept. `scout.memory.secrets` is deliberately
  noisy in one direction: a missed key ends up in a prompt, a wrongly refused
  line costs one rephrase. The value need not follow the word directly ("the
  password for my gmail is ..."), and digits after "OTP" or "PIN" are one; a six
  digit PIN code is a postal address and is kept (T2.69).
- **A machine with no model still remembers.** The embedding model is
  downloaded on first use; until it is there, memories are saved without
  vectors and recall matches words instead of meaning. Worse, and honestly
  so -- "remember my editor is vs code" still comes back when the user asks
  about their editor.
- **Pinned memories do not use up the five.** A pinned memory is one the user
  said always applies, so a turn gets the five nearest *plus* those.
- **A pinned memory made inside the forget window still goes.** §4.5 protects
  pinned memories "older than the hour"; one pinned ten minutes ago is part of
  what the user is taking back.
- **The kind is a guess, and cheap.** `preference` or `fact`, from how the
  line reads. The kinds order nothing in v0.2 beyond what the panel shows, so
  a wrong guess costs a label, not an answer.

Still open after T2.19:

- ~~The embedding model is fetched by fastembed on first use and verified by
  fastembed, not pinned in `models.toml` with a digest like every other model
  Scout downloads.~~ **Closed (T2.45).** Five entries in `models.toml`, pinned
  at one revision of `Qdrant/bge-small-en-v1.5-onnx-Q` with a SHA-256 each:
  the weights, the tokenizer, its configuration, the model configuration and
  the special-token map. `FastEmbedder` is given that folder and told to use
  it as it stands, so nothing is downloaded at a user's first memory and
  nothing unverified is loaded. With the files absent it does not fetch them:
  it raises, and `Keeper` falls back to matching words, which is the same
  behaviour a core with no model configured already had.
- The panel and its five frames landed in T2.20: the set is pushed on every
  change, editing and pinning go straight to the keeper, forgetting goes
  through the `memory` tool so a click is in the audit chain (T2.43), and
  "forget the last hour" is a button that asks first. The tray opens it,
  because §6's refusal in an untrusted turn tells the user to use the panel and
  a user who has just been refused is not going to be able to ask for it out
  loud.
- **What is worth proposing, and when, is still undecided.** §4.2 names two
  paths in and only one of them is built: an explicit "remember ..." saves, and
  the proposal path has every piece except the judgement. `propose_memory` on
  the core holds a line and asks; the only thing that calls it is a `remember`
  refused in an untrusted turn (T2.64). A heuristic that
  proposes the wrong things is worse than a Scout that proposes nothing, so it
  is recorded as T3.30 rather than guessed at here.
