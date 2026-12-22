# Feature specs

One file per feature, from the catalogue in `../01-features.md`. Every spec
follows `_template.md`; a test asserts that each one has all twelve sections,
between four and ten acceptance criteria, and `Status: Draft`.

| Spec | Feature | Release | Owner role |
| --- | --- | --- | --- |
| [F1](F1-activation.md) | Activation | v0.1 | VC |
| [F2](F2-speech-to-text.md) | Speech-to-text | v0.1 | VC |
| [F3](F3-text-input.md) | Text input | v0.1 | IP |
| [F4](F4-spoken-replies.md) | Spoken replies | v0.1 | VC |
| [F5](F5-talk-to-type.md) | Talk-to-type | v0.1 | VC |
| [F6](F6-open-and-search.md) | Open and search | v0.1 | BD |
| [F7](F7-system-controls.md) | System controls | v0.1 | BD |
| [F8](F8-chat-and-qa.md) | Chat and Q&A | v0.1 | BD |
| [F9](F9-orb-and-tray.md) | Orb and tray | v0.1 | IP |

F10 to F23 are written when their release starts (T2.1, T3.1).

Draft means the behaviour is agreed enough to build against and the open
questions are listed, not that every question is answered. Promoting a spec past
Draft is a deliberate edit, which is why a test checks the word.

The evaluation commands in section 11 of each spec are collected in
[`../../../tests/eval/commands.yaml`](../../../tests/eval/commands.yaml).
