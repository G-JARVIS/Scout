# F21 — Suggestions

> Status: Draft · Release: v0.3 · Priority: P2 · Owner role: BD
> Tasks: T3.13 (suggestions)

## 1. Problem

Some commands have an obvious next one. Somebody who has just opened an
assignment often wants a timer, and will not think to ask for it. An assistant
that offered everything it could think of would be switched off within a day.

## 2. Scope

**In.** Offering at most one next step when a command has finished, taking a yes,
and recording what happened to the offer.

**Out.** Offers at any other time: Scout does not act or speak unasked. Learning
from the user's habits. Proposing a memory (F15 §4.2, T3.30), which is a different
question. Tips about Scout's features.

## 3. User stories

- As a student, I want to be offered a focus timer when I open an assignment, so
  that I start one without thinking of it.
- As a user, I want to ignore an offer by doing nothing, so that it never costs me
  anything.
- As a user, I want to switch them off, so that I decide how much Scout talks.

## 4. Behaviour

1. When a command ends with `ok`, the core looks in a **fixed table**: this tool,
   having just run, may be followed by that one. No match means no offer, and that
   is the usual case.
2. The table ships with Scout. It is not written by the model or by plugins: an
   offer the model made up after reading a page would be the page's offer.

   | After | Offers |
   | --- | --- |
   | `files.open_file` | `modes.start_mode` with `focus`, while there is a mode of that name |
   | `modes.stop_mode` | `tasks.list_tasks` |
3. An offer is made only when all of these hold: the command took the **rule route**
   and finished `ok`, the tool it would run is T0 or T1 and is loaded, the current
   mode allows it, and **nothing was offered in the last ten minutes**. A turn the
   model ran has read a tool's answer, which is content from outside.
4. `suggestion.offered` carries one short line, shown under the reply. It is not
   spoken (§12).
5. **Yes is a click.** The core then runs the offered command as a new turn on the
   `panel` route, through the Guard like any other.
6. **Silence is no.** The offer goes away after 15 s, or as soon as the user does
   anything else. A yes that comes later runs nothing. The microphone is not opened to wait for an answer: nothing is
   recorded before a trigger (`03-command-pipeline.md` §1).
7. Each offer is a row in `suggestions`: `accepted` is 1, 0 or null for ignored. It
   is written as ignored when the offer is made, so silence needs nothing to happen.
8. An accepted offer does not lead to another one. A chain of offers is a
   background agent with extra steps.

## 5. Interfaces

| Direction | Message or tool | Notes |
| --- | --- | --- |
| ← | `suggestion.offered` | `suggestion_id`, `command_id`, `text`. In the protocol; the core never sends it yet |
| → | `suggestion.answered` | `accepted`. Silence is not sent |
| → | `settings.set` | On or off: `suggestions` |
| ← | `settings.changed` | Also sent at connect, so that the switch shows what is so |

This feature adds no tools.

## 6. Risk tier and Guard rules

**T0** per the design spec's table: an offer does nothing.

- Accepting an offer is the user's request, and what it runs has its own tier.
  Nothing above T1 is ever offered, so an offer is never a road to a confirmation
  the user did not see coming.
- An answer names an offer the core made and has not closed. Any other id is
  dropped.
- The line shown is a sentence from the table. It holds nothing the user said, no
  file name and no page title.

## 7. Privacy

- Offers are worked out on the device from the tool that just ran. Nothing extra
  is sent anywhere.
- A row in `suggestions` goes when its command goes: at 90 days by default, or with
  "forget the last hour".
- INFO logs that an offer was made and how it ended; not its text.

## 8. Acceptance criteria

- **AC1.** Given a command with an entry in the table, when it finishes `ok`, then
  exactly one offer is made.
- **AC2.** Given a command that failed, was cancelled or was refused, when it ends,
  then nothing is offered.
- **AC3.** Given an offer, when the user does nothing for 15 s, then it goes, the
  row says ignored, and nothing runs.
- **AC4.** Given an offer, when the user clicks yes, then its command runs through
  the Guard and is recorded like any other.
- **AC5.** Given a turn that read a page, the screen or the clipboard, when it
  finishes, then nothing is offered.
- **AC6.** Given an accepted offer, when its command finishes, then no second offer
  follows.
- **AC7.** Given an offer, when it is on screen, then the microphone is not open.
- **AC8.** Given the setting is off, when any command finishes, then nothing is
  offered and no row is written.

## 9. Test plan

| Suite | What it covers |
| --- | --- |
| Unit | The table against the manifests: every entry names a loaded tool at T0 or T1; each rule in §4.3 |
| Integration | Offer, accept, ignore and refuse, to the recorded rows |
| Evaluation | The commands in §11 |
| Safety | No offer after untrusted content; an answer with a made-up id runs nothing |
| Manual | A week of use: how many offers were accepted |

## 10. Performance budget

| Stage | Target | Source |
| --- | --- | --- |
| Offer shown after the reply | under 100 ms | This spec |
| Time added to a command | none | The offer is worked out after the reply |

## 11. Evaluation commands

An offer is not a command. These are what users say around one.

| Text | Language | Route | Expected tool calls |
| --- | --- | --- | --- |
| no thanks | en-IN | llm | none |
| stop suggesting things | en-IN | llm | none, settings only |
| what should i do next | en-IN | llm | `list_tasks` |
| why did you suggest that | en-IN | llm | none |
| start a focus timer | en-IN | llm | `start_mode` |
| nahi chahiye | hinglish | llm | none |
| suggestions band karo | hinglish | llm | none, settings only |
| ab kya karu | hinglish | llm | `list_tasks` |
| ye kyun bola | hinglish | llm | none |
| focus timer laga do | hinglish | llm | `start_mode` |

These stay out of the golden set for now (F17 §11).

## 12. Open questions

- **What else belongs in the table?** It starts with two entries. The design spec's
  example is a focus timer after opening an assignment. Scout knows only that a file
  was opened, so it offers one after any file, and the wait of ten minutes is what
  keeps that bearable. More entries should come from the team's own use.
- **Most commands the model handles get no offer**, since only the rule route does.
  Letting them through is safe if the table alone decides, but it is a change to
  what "untrusted" stops, and so not one to make quietly.
- Is ten minutes right? Assumed.
- **Rules or the model?** A model would make better offers, at the cost of a call
  after every command and of a way in for whatever the turn read. Assumed: rules.
- Is an offer spoken? The design spec lists it after the spoken reply and does not
  say. Assumed: shown only, since a voice after every command is what gets it
  switched off.
- Can the user say yes instead of clicking? Assumed: no in v0.3. Holding the hotkey
  and saying "yes" could work later, with nothing listening in between.
- On or off to begin with? Assumed: on. The switch is on the card itself and in
  "Usage and privacy".
- Should Scout stop offering something that is always ignored? The rows would show
  it. Assumed: not in v0.3.
- May an offer create a task? F14 §12 assumed no. This spec agrees.
