# F22 — Offline mode

> Status: Draft · Release: v0.3 · Priority: P2 · Owner role: BD
> Tasks: T3.14 (the Ollama adapter and the switch), T3.15 (showing the provider)

## 1. Problem

The user is told that only what a request needs leaves the laptop, and only to the
company they picked. Some users want the answer to be "nothing, to nobody". Setup
offered them a local model in v0.2, when Scout had nothing that could talk to one.

## 2. Scope

**In.** An adapter for Ollama. One switch that keeps speech and thinking on the
device. Showing at all times which provider is in use and whether it is local.
Saying plainly what the laptop can manage.

**Out.** Installing Ollama or downloading its models. Blocking the internet:
"open YouTube" still opens YouTube. Reading pictures with a local model (T3.28).
Switching by itself when the connection drops.

## 3. User stories

- As a privacy-conscious user, I want one switch that keeps my words here, so that
  I do not have to work out which three settings matter.
- As a student on a train, I want simple commands to go on working, so that Scout
  is not dead without a signal.
- As a user, I want to see where my words are going, so that I never have to
  wonder.

## 4. Behaviour

1. Offline mode is three things together: the provider is `ollama`, speech is
   transcribed here (`stt_engine = "local"`), and **no cloud provider is used as a
   fallback**. The switch is one setting, `offline`, that overrides the others.
2. Turning it off brings back the provider and the transcription choice that were
   there before. They were never written over, so there is nothing to restore.
3. The rest already runs here: the rule router, Piper, the wake word, and the
   memory search.
4. The adapter speaks to Ollama on this laptop and turns its tool calls into the
   same requests every other provider makes. Limits, budget and the Guard do not
   change. Tokens are counted, though they cost nothing. The model is asked to hold
   16,384 tokens, because Ollama's own default is 4,096 and it cuts a longer
   conversation from the front, where the rules are, without saying so. One that
   would still be too long is refused rather than sent.
5. Before switching, the core checks and says what it found: Ollama is not running,
   the model is not there, the model cannot call tools, or the laptop has less than
   16 GB of memory. The last is a warning; the others stop the switch and name what
   to do. The model is the one used last, or else the first in Ollama that can call
   tools.
6. If Ollama stops later, a command that needs it gets `provider_unavailable`, and
   the commands the rules know go on working. **Scout never moves to a cloud
   provider by itself.**
7. The provider's name and "on this laptop" or "sent to <name>" are shown in the
   panel, and a line under the orb always says where the words go. `hello.ok.offline`
   says it at connect and `provider.changed` after that. A turn that is running when
   the provider changes is cancelled: it holds the provider it began with, and a
   question about sharing the screen would name the new one.

## 5. Interfaces

| Direction | Message or tool | Notes |
| --- | --- | --- |
| → | `settings.set` | The switch: `offline`, true or false |
| ← | `settings.changed` | |
| ← | `hello.ok` | `offline`, already there |
| ← | `provider.changed` | Its name, whether the model and speech are here, and a warning if there is one |
| ← | `error` | `provider_unavailable` |

This feature adds no tools: a page that could turn offline mode off would be a
page that could have the user's words sent away.

## 6. Risk tier and Guard rules

No tier: it is a setting.

- A local model is trusted no more than a cloud one. Its tool calls are checked
  against the schema and rated the same way, and smaller models follow injected
  instructions more readily, not less.
- **The address has to be this laptop** (`127.0.0.1`, `::1` or `localhost`).
  `providers.base_url` can hold any address, and an Ollama on another machine is
  not offline. Such a row still works, and is shown as "sent to" that address. The
  switch is refused while there is one.
- **The model has to be this laptop's as well.** Ollama lists models that run on its
  own servers beside the local ones, and answers for them from the same address.
  They are never picked, and the list is read again before every request.
- A proxy set for the whole computer is not used for Ollama.
- T2 for reading the screen and the clipboard stays, and so does the preview.

## 7. Privacy

- In offline mode no transcript, memory, page or clipboard text leaves the laptop.
  What a tool does is separate: a web search sends its words to a search engine,
  and the screen has to say so rather than promise "nothing leaves".
- The preview (F12) names Ollama and says "on this laptop".
- INFO logs the kind of provider and the model, as today.

## 8. Acceptance criteria

- **AC1.** Given the switch is turned on, when it is done, then the provider is
  local, transcription is local and no cloud fallback is set.
- **AC2.** Given offline mode, when any command runs, then nothing is sent to a
  provider that is not on this laptop.
- **AC3.** Given offline mode and Ollama stopped, when a command needs the model,
  then Scout says so and does not try a cloud provider.
- **AC4.** Given no network at all, when the user says "volume 30", then it works.
- **AC5.** Given Ollama is not running or the model is missing, when the switch is
  turned on, then nothing changes and Scout says what is missing.
- **AC6.** Given less than 16 GB of memory, when the switch is turned on, then the
  user is warned and may go on.
- **AC7.** Given a provider address that is not this laptop, when it is in use, then
  it is never shown as offline.
- **AC8.** Given any provider, when the panel is open, then its name and whether it
  is on this laptop can be read there.

## 9. Test plan

| Suite | What it covers |
| --- | --- |
| Unit | The adapter against recorded replies; what counts as this laptop; the switch and back |
| Integration | A whole command with a stand-in for Ollama on a local port; Ollama going away in the middle |
| Evaluation | The golden set against a real local model, by hand, as a figure and not a gate |
| Safety | No connection leaves the laptop in offline mode; no silent change to a cloud provider |
| Manual | A 16 GB laptop with the network off |

## 10. Performance budget

| Stage | Target | Source |
| --- | --- | --- |
| Commands on the rule route | about 1.2 s, unchanged | `03-command-pipeline.md` §7 |
| Local model, first word | measured and reported, no target | The design spec's 300 to 800 ms is for a fast cloud model |
| Whole request | 60 s | `03-command-pipeline.md` §4 |

## 11. Evaluation commands

| Text | Language | Route | Expected tool calls |
| --- | --- | --- | --- |
| go offline | en-IN | llm | none, settings only |
| are you online | en-IN | llm | none |
| where do my words go | en-IN | llm | none |
| which model are you using | en-IN | llm | none |
| keep everything on my laptop | en-IN | llm | none, settings only |
| offline ho jao | hinglish | llm | none, settings only |
| kya tum online ho | hinglish | llm | none |
| meri baat kahan jaati hai | hinglish | llm | none |
| kaunsa model use kar rahe ho | hinglish | llm | none |
| sab kuch laptop pe hi rakho | hinglish | llm | none, settings only |

"Which model are you using" is only answered truthfully if the core tells the
model, or answers it itself. The prompt does not hold it today.

These stay out of the golden set for now (F17 §11).

## 12. Open questions

- Settled in T3.14: setup's "Use a local model instead" turns the switch on, and says
  what is missing when it cannot. A user of the beta who picked it, and has had no
  model since, is asked again.
- **Not tried against a real Ollama.** It is not installed on the laptop this was
  built on. The adapter follows Ollama's own source and API page, and the tests use a
  stand-in with those shapes.
- **Which model?** The design spec says "a small local model". It has to call tools
  and cope with Hinglish, and somebody has to measure that. Not assumed.
- Settled: the screen says "On this laptop only" and "Keep my words on this laptop".
  "Offline" is the name in the code; the user may be online the whole time.
- The reference laptop has 8 GB and the design spec keeps Ollama to 16 GB and up,
  so the v1 targets cannot be measured in offline mode on it.
- What about web tools in offline mode? Assumed: they work and say so.
- Must the preview still ask when nothing leaves the laptop? Assumed: yes, one rule
  for every provider.
- No fallback provider is configured anywhere today, although ADR 0003 describes
  one and the class exists. AC1 and AC3 are there for the day one is.
