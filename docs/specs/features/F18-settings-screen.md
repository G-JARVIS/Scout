# F18 — Settings screen

> Status: Draft · Release: v0.3 · Priority: P0 · Owner role: IP
> Tasks: T3.5 (settings panels), T3.8 (export and delete), T3.32 (opened from the tray)

The other half of F18. First-run setup and the installer are in
[F18-settings-and-onboarding.md](F18-settings-and-onboarding.md), whose criteria
are cited by number and stay as they are.

## 1. Problem

Setup asks for what Scout needs once. After that, changing the hotkey, the
language or the model means editing a file, and the privacy promises -- take my
data out, delete all of it -- have no button at all.

## 2. Scope

**In.** One screen with seven sections: General, Voice, Wake word, Providers,
Privacy, Plugins, Modes. Showing what each setting is now, changing it, and
saying when the change takes effect. Exporting and deleting data.

**Out.** The first-run wizard. The rules for approving a plugin (F10) and for
running a mode (F11); this screen shows F10's panel and gives F11 the editor it
is missing. Usage stats (F23) and the action log (F17). The look of the screen,
which belongs to the design system (`08-design-system.md`).

## 3. User stories

- As a user, I want to change my hotkey without opening a file, so that a clash
  with another app is a small problem.
- As a user, I want to see which company receives my words and change it, so that
  the choice stays mine.
- As a user, I want to export everything and to delete everything, so that
  "your data is yours" is something I can test.
- As a user, I want to make a mode of my own, so that Scout fits how I work.

## 4. Behaviour

1. The screen opens from the tray. No tool opens it, for the reason F10 §6 gives:
   a model must not be able to put a user in front of a setting at a chosen
   moment.
2. **The core sends the current values.** Today it sends a setting only after it
   has changed, so a screen would open blank. A `settings.listed` frame on every
   connection and after every change is proposed (§5). It never carries a secret.
3. A change is sent with `settings.set` when the user makes it; there is no Save
   button. The control shows the new value when `settings.changed` comes back,
   and goes back to the old one with the reason when the core refuses.
4. A setting the running core has already read says "from the next start" beside
   it. Which ones do is the core's to say, not the shell's to guess.
5. The sections:

| Section | Holds | Exists today |
| --- | --- | --- |
| General | Name, language, time zone, hotkey, theme, start at login, start minimised, start-up briefing | All |
| Voice | Scout's voice, speaking rate, spoken replies on or off, reply length, humour, reply language; where transcription happens | Only where transcription happens (`stt_engine`) |
| Wake word | Off, bundled, or a model file in Scout's models folder; whether to listen on battery | All |
| Providers | The active provider, its model and address, its key, the daily token budget | The provider and the budget; storing a key |
| Privacy | Masking, how long each kind of data is kept, export, forget the last hour, sign out of all sites (F20), delete everything | All in the core except signing out, which comes with F20; no screen |
| Plugins | F10's panel | All |
| Modes | List, create, edit, delete | The table and the checks; no messages |

6. **Keys.** A key is stored exactly as setup stores it (F18 setup §4.5): by the
   shell running `scout keys set --stdin`, never in a frame. The screen shows
   "stored" or "missing" and never any part of a key. Removing one needs a second
   command beside it, since the shell can only store today.
7. **Sending audio away is said out loud.** Choosing cloud transcription states,
   before the change is made, that the recording itself goes to that company
   (`04-security-privacy.md` §6). Turning masking off says what will no longer be
   hidden.
8. **Export** sends `data.export` and shows the path of the zip when it is ready.
9. **Delete.** The user picks the last hour, all memories, or everything. Each is
   its own button with what will go in plain words. All three need the word
   `DELETE` typed. "Everything" also asks whether the provider keys go too, with
   the box unticked. Anything the core could not remove is listed by name. After
   "everything" the core stops, the shell starts a new one, and setup begins.
10. **Modes.** The editor offers only tools that a mode may use: T0 and T1, from
    loaded plugins. The core checks the mode again on saving (`scout.modes`), and
    the refusal names the step.

## 5. Interfaces

| Direction | Message or tool | Notes |
| --- | --- | --- |
| ← | `settings.listed` | **Proposed.** Every setting the shell may change: key, value, whether it applies now or from the next start |
| → | `settings.set` | One key and value |
| ← | `settings.changed` | What was written |
| ← | `error` | Why a change was refused |
| → | `data.export` / `data.erase` | Built in T2.72 |
| ← | `data.export.ready` / `data.erased` | The path; what could not be removed |
| → | `memories.forget_recent` | F15's own button, kept in the memory panel |
| ← → | `modes.listed`, `modes.saved`, `modes.deleted` | Named by F11 §5; not in the protocol yet |
| Tauri | `store_provider_key(provider, key)` | Exists |
| Tauri | `remove_provider_key(provider)` | **Proposed.** Runs `scout keys remove` |

`tts.enabled`, `tts.voice` and `tts.rate` are named by F4 §5, but the core
refuses them today: `apply_setting` does not know the prefix.

This feature adds no tools.

## 6. Risk tier and Guard rules

No tier: a setting is changed by the user's own click and never by a tool.
Changing a security setting is T4 for a tool (`04-security-privacy.md` §1).

- No plugin and no model can read or change a setting, export or delete.
- The set of keys the shell may write stays an allow-list (F18 setup §6).
- A value is checked before it is stored. The `retention.*` keys are not checked
  today: anything is stored, and an unreadable value quietly becomes the default.
  A screen that shows "7 days" while 90 apply would be lying.
- The ceilings hold whatever is typed: eight steps, sixty seconds, a daily budget
  that cannot be "no limit".
- A confirmation that arrives while the screen is open comes in front of it.

## 7. Privacy

- A setting's name is logged at INFO, never its value.
- No frame carries a key. `settings.listed` says whether one is stored.
- The export holds everything in readable form. The screen says so, and that the
  file is the user's to look after.
- Deleting everything leaves the speech models, added plugins and `config.toml`
  (`06-data-model.md` §3). The screen says that before the user types the word.

## 8. Acceptance criteria

- **AC1.** Given a running core, when the screen opens, then every section shows
  the values in force, and none is blank or a guess.
- **AC2.** Given a valid change, when the user makes it, then it is written, the
  control shows what the core stored, and it is still there after a restart.
- **AC3.** Given a value the core refuses, when the user enters it, then the
  control returns to the old value and says why.
- **AC4.** Given a setting read only at start, when it is changed, then the screen
  says it applies from the next start.
- **AC5.** Given a provider key, when it is stored or removed, then no frame, log
  line or setting has held it and the screen says which it is now.
- **AC6.** Given cloud transcription, when the user chooses it, then the screen
  says the audio will leave this laptop before the change is made.
- **AC7.** Given an export, when it is ready, then the screen shows where it is.
- **AC8.** Given "delete everything", when the word typed is not `DELETE`, then
  nothing is sent; when it is, then the user has been asked about the keys and
  setup opens afterwards.
- **AC9.** Given a mode with a step above T1, when the user saves it, then it is
  refused and the step is named.
- **AC10.** Given the keyboard alone, when the user goes through the screen, then
  every control can be reached, read and used.

## 9. Test plan

| Suite | What it covers |
| --- | --- |
| Unit | Each key's checks, retention included; which keys apply at once; what the list may hold |
| Integration | Change, restart, read back; export; each kind of delete; saving a mode |
| Shell | Refusal puts the old value back; the typed word; the keys question; keyboard order |
| Evaluation | The commands in §11 call no tool |
| Safety | No key in a frame or a log; no tool reaches a setting; a key outside the allow-list is refused |
| Manual | Every section on a real install, with a screen reader once |

## 10. Performance budget

| Stage | Target | Source |
| --- | --- | --- |
| Screen open with its values | under 300 ms | This spec |
| A change written and shown | under 200 ms | This spec |
| Export of 90 days | under 10 s | This spec |

## 11. Evaluation commands

| Text | Language | Route | Expected tool calls |
| --- | --- | --- | --- |
| open settings | en-IN | llm | none, settings only |
| change my hotkey | en-IN | llm | none, settings only |
| delete all my data | en-IN | llm | none, settings only |
| export my data | en-IN | llm | none, settings only |
| use a different model | en-IN | llm | none, settings only |
| settings kholo | hinglish | llm | none, settings only |
| hotkey badal do | hinglish | llm | none, settings only |
| mera sara data delete kar do | hinglish | llm | none, settings only |
| mera data export karo | hinglish | llm | none, settings only |
| dusra model use karo | hinglish | llm | none, settings only |

"Open settings" matches `open {name}` today, so it would look for an app called
"settings" and may open Windows' own. T3.32 has to decide which is meant.

These stay out of the golden set for now (F17 §11).

## 12. Open questions

- **What are the voices?** The design spec lists "voice" as a setting; one Piper
  voice is pinned. A choice means pinning more in `models.toml`.
- **What does "short or normal" reply length mean?** F4 §4 already caps a spoken
  reply at two sentences. Assumed: short is one sentence, normal is F4's rule,
  and the full text is always on screen.
- **Does humour stop when something fails?** `00-product.md` asks the same.
  Assumed: yes, a failure is always plain.
- Reply language: the design spec has both "answers in the language the user
  spoke" and a reply-language setting. Assumed: the setting is "same as mine",
  English or Hinglish, and "same as mine" is the default.
- **Limits on retention.** The design spec gives "7 days to forever" for
  conversations only. Assumed: the audit log may be lengthened but not cut below
  conversations; metrics and logs take 7 days or more.
- Should the audit log's window be a setting at all? Shortening it is a way to
  lose the record of what Scout did.
- Training a wake word from the screen: the design spec allows "train their own",
  but the trainer needs tools an installed Scout does not have. Assumed: the
  screen picks an existing file only.
- Which settings can apply at once? Assumed: whatever the core can rebuild
  between commands, and T3.5 lists the rest.
- Erasing "memories" and "the last hour" is also in the memory panel (F15), where
  no word is typed. Two rules for one action need to become one.
