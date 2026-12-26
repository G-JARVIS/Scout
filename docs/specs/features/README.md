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
| [F10](F10-plugin-system.md) | Plugin system | v0.2 | IP |
| [F11](F11-workspace-modes.md) | Workspace modes | v0.2 | IP |
| [F12](F12-explain-screen.md) | Explain screen | v0.2 | IP |
| [F13](F13-drafts.md) | Drafts | v0.2 | IP |
| [F14](F14-tasks-and-reminders.md) | Tasks and reminders | v0.2 | IP |
| [F15](F15-memory.md) | Memory | v0.2 | BD |
| [F16](F16-startup-briefing.md) | Startup briefing | v0.2 | IP |
| [F17](F17-action-log-and-undo.md) | Action log and undo | v0.3 | IP |
| [F18](F18-settings-and-onboarding.md) | Settings and onboarding: setup and the installer | v0.3 | IP |
| [F18](F18-settings-screen.md) | Settings and onboarding: the settings screen | v0.3 | IP |
| [F19](F19-files.md) | Files | v0.3 | IP |
| [F20](F20-browser-tasks.md) | Browser tasks | v0.3 | IP |
| [F21](F21-suggestions.md) | Suggestions | v0.3 | BD |
| [F22](F22-offline-mode.md) | Offline mode | v0.3 | BD |
| [F23](F23-usage-stats.md) | Usage stats | v0.3 | BD |

F18 is two files. The beta installer needed setup before the rest of v0.3 (T2.41),
and its criteria are cited by number, so the settings screen has its own (T3.0).

Draft means the behaviour is agreed enough to build against and the open
questions are listed, not that every question is answered. Promoting a spec past
Draft is a deliberate edit, which is why a test checks the word.

The evaluation commands in section 11 of each spec are collected in
[`../../../tests/eval/commands.yaml`](../../../tests/eval/commands.yaml), except
those written in T3.0 for v0.3: that set is fixed at 100 (`07-quality.md` §1), and
their tools do not exist yet.
