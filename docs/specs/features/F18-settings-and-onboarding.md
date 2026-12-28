# F18 — Settings and onboarding

> Status: Draft · Release: v0.3 · Priority: P0 · Owner role: IP
> Tasks: T2.41 (first-run setup), T2.24 (installer and release)

## 1. Problem

Everything Scout does needs something chosen first: a name to greet, a language
to transcribe, a key or a local model to think with, and 215 MB of weights to
hear and speak with. None of it can be guessed, and a user who has to find a
settings file, a terminal or Credential Manager before Scout answers once will
not get as far as the first command. `01-features.md` lists this as F18 and
`07-quality.md` §12 gives the shape: seven steps, under ten minutes, on a fresh
Windows 11 account.

The installer is the same problem one step earlier. A beta installer that asks
for administrator rights contradicts `04-security-privacy.md` §2 — Scout never
elevates — and an installer somebody has to build by hand is an installer that
is built differently every time.

## 2. Scope

**In.** The first-run wizard and what it writes; where a provider key goes and
how it gets there; the model download and its progress; the packaged core; the
per-user installer; the release workflow that produces it.

**Out.** The settings screen for an installed Scout, which has a spec of its own:
[F18-settings-screen.md](F18-settings-screen.md) (every setting here is written
through the same path; the screen was T2.54 and is now T3.32). Code signing
(T3.21), and updates (T3.18), which are `07-quality.md` §8. The plugins screen, which is F10's. Anything that downloads the
weights outside setup.

## 3. User stories

- As a new user, I want to install Scout without an administrator password, so
  that I can try it on my own laptop.
- As a new user, I want to be asked for everything Scout needs once, in order,
  so that nothing fails later for a reason I cannot see.
- As a new user, I want to paste a free key and be told where it is kept, so
  that I know what I have just handed over.
- As a user with no key, I want to choose a local model instead, so that Scout
  works offline.
- As a user, I want to see the download move, so that a quiet five minutes does
  not look like a hang.
- As a user, I want to be told what stays on this laptop before I speak to it.

## 4. Behaviour

1. The shell shows the wizard whenever the core says something is outstanding,
   and nothing else: no orb, no command box. An orb that cannot hear, answer or
   speak has nothing to show.
2. The seven steps of §12, in order: the name and language; the hotkey and a
   microphone test; the provider key or the offline choice; the model download;
   the privacy and permissions screen; a demo command. (§12 counts the name and
   the language as two; they are one screen.)
3. **The core decides what is outstanding**, and sends it on every connection.
   The shell cannot see Credential Manager or the models folder, so a wizard
   that worked it out for itself would either ask twice or skip a step. A shell
   that restarts mid-wizard picks the step back up.
4. Three of the steps are ones the core can report on — a name, a provider, the
   models. The other three leave no trace it could read: a hotkey always has a
   value, and nobody can tell from the outside whether a privacy screen was
   read. Those are finished by the user clicking past them.
5. **The key never travels over IPC.** `05-ipc-protocol.md` §8 forbids it. The
   shell runs the core as a child process — `scout keys set <provider> --stdin`
   — and writes the key to its standard input, so onboarding stores a key
   through exactly the path the command line already uses. Not a command-line
   argument: another process on the machine can read that.
6. The core cannot know a key was stored that way, so the shell asks it to look
   again (`setup.refresh`).
7. The download starts itself when its step opens, reports progress at most a
   hundred times per model, and stops at the first failure: one cause, usually
   no network, explains the rest, and nine failures help nobody. A failure says
   what happened and offers to try again.
8. Every answer is written where that setting lives — the profile row, the
   settings file or the settings table — and a key the shell may not change is
   refused with a message rather than dropped.
9. The last step runs one command (`what is on today`) that needs nothing but
   Scout, so the first thing the user sees work is their own voice or typing.
10. Finishing is recorded with the version that finished it, so a later version
    can add a step without repeating the whole wizard.
11. The installer is per-user: no administrator, nothing outside the user's own
    profile, no service. It carries the core and the registry of weights, and
    never the weights themselves. The one setting that names the packaged core
    is kept in `tauri.bundle.conf.json` and merged in only by the release
    workflow: Tauri checks resource paths when the crate is compiled, so a path
    that exists only after a release build would make the ordinary Rust checks
    fail everywhere else.

## 5. Interfaces

| Direction | Message or tool | Notes |
| --- | --- | --- |
| ← | `setup.status` | What is outstanding, on every connection |
| → | `setup.refresh` | Look again: something outside IPC changed |
| → | `setup.completed` | The user finished the wizard |
| → | `mic.test` | Open or close the microphone for step 2 (T3.31) |
| ← | `mic.level` | How loud it is; nothing is kept. The test ends by itself after 20 s |
| → | `settings.set` | One setting, by key |
| ← | `settings.changed` | What was written, echoed back |
| → | `models.ensure` | Download what is pinned and missing |
| ← | `models.progress` | Bytes, model and position in the run |
| ← | `models.ready` | What was installed, what is still missing, why |
| Command | `scout keys set <provider> --stdin` | The only way a key is stored |
| Tauri | `store_provider_key(provider, key)` | Runs that command, writes stdin |

No tool starts setup: it is a state the core reports, not an action, and a tool
that could open the wizard could ask a user for a key at a chosen moment.

## 6. Risk tier and Guard rules

**T0/T1.** Setup reads what is installed and writes settings and one secret; it
performs no action on the machine's behalf and asks for no confirmation.

Guard rules specific to this feature:

- A key is never in a frame, a log line, an error message or a setting file.
  The shell holds it for the length of one function call.
- The shell may change only the settings named in `apply_setting`. A frame
  naming `database.key`, `provider_api_key` or a path is refused, so a
  settings frame can never become a way to rewrite the store's own key.
- The wizard stands aside for a confirmation. A Guard question is about an
  action that is waiting, which outranks setup.
- The installer never requests elevation, in the manifest as well as in the
  code: a manifest that asked would prompt before any of Scout's own code runs.
- A model is installed only if its digest matches what `models.toml` pins, and
  a mismatch deletes what was downloaded.

## 7. Privacy

- The status frame says *whether* a key exists, never which or what. The field
  is called `has_key` for that reason.
- The privacy screen is part of setup, not a document elsewhere: what stays on
  the laptop, what reaches the model, that screen and clipboard content is
  shown before it is sent, and that Scout never runs as administrator.
- INFO logs that a setting changed and which key; never the value, and never
  anything about a secret but its reference.
- Nothing about setup leaves the device. The only outbound traffic is the model
  download, to the URLs `models.toml` pins.

## 8. Acceptance criteria

- **AC1.** Given a fresh account, when the shell connects, then the core says
  the name, provider and models are outstanding and the wizard opens on the
  first of them.
- **AC2.** Given a name is entered, when the core records it, then the wizard
  moves on — on the core's answer, not on the click.
- **AC3.** Given a key is pasted, when it is stored, then no frame has carried
  it, the provider is recorded, and the core reports a key exists.
- **AC4.** Given no key, when the user chooses the local model, then the
  provider step is answered with no key at all.
- **AC5.** Given models are missing, when that step opens, then the download
  starts once and its progress reaches the bar.
- **AC6.** Given the network fails, when the download stops, then the wizard
  says why and offers to try again.
- **AC7.** Given the wizard is finished, when the user says so, then the core
  records the version and the shell shows the orb.
- **AC8.** Given a setting the shell may not change, when it is sent, then it
  is refused with a message and nothing is written.
- **AC9.** Given a confirmation arrives mid-wizard, when it is shown, then the
  wizard stands aside.
- **AC10.** Given a tagged commit, when the release workflow runs, then it
  builds the core, bundles a per-user installer, and drafts a GitHub Release
  with the installer and the bill of materials attached.

## 9. Test plan

| Suite | What it covers |
| --- | --- |
| Unit | Which step is outstanding; where each setting is written; what is refused; the registry and its digests; the packaging wiring |
| Integration | The real session, frame by frame, through all seven steps, including a failed download |
| Shell | The wizard's order, the key path, the progress bar, standing aside |
| Evaluation | Not a command; the demo command is an existing row |
| Safety | No frame and no log carries a key; the installer never elevates |
| Manual | A real install on a clean Windows 11 account, timed against §12 |

## 10. Performance budget

| Stage | Target | Source |
| --- | --- | --- |
| Whole setup, excluding the download | under 5 min | §12 |
| Whole setup, including the download | under 10 min | §12 |
| Model download, 215 MB | under 4 min on 10 Mbps | This spec |
| Progress frames per model | at most 100 | This spec |
| Installer size | under 400 MB | This spec |

## 11. Evaluation commands

Setup is not a command: it is a state the shell shows. The demo command in the
last step is `what is on today`, which is already an evaluation row (F16 §11),
and the commands users say about their settings belong to T2.54's screen.

## 12. Open questions

Settled in T2.41 and T2.24:

- **The core says what is outstanding; the shell walks it.** The alternative —
  the shell checking each thing — cannot work: Credential Manager and the
  models folder are not visible from the interface, and the two would disagree
  the first time a user stored a key themselves.
- **A key goes on standard input.** Not over IPC (§8 forbids it) and not as an
  argument (any process can read a command line). It means the wizard stores a
  key through the same code `scout keys set` uses, rather than a second
  implementation in Rust.
- **Three steps the core cannot see are advanced by the user.** The first
  version keyed the hotkey screen to the name step, which finished it the
  moment a name was entered and skipped the screen. The shell's tests caught
  it; `answerable()` is the fix.
- **The status is sent on every connection, unlike the briefing.** A shell that
  restarted mid-wizard has to pick the step back up.
- **The store is read on the event loop and the digests in a thread.** A
  SQLite connection belongs to the thread that opened it, and hashing 215 MB of
  weights does not belong on the loop. `status()` takes the model state as an
  argument for that reason.
- **The packaged core is a folder, not a single file.** A one-file build
  unpacks itself on every start; the speech stack takes longer than §2's
  two-second budget to unpack on a cold disk.
- **The release is drafted, never published.** The installer is unsigned until
  T3.21, so somebody installs it on a clean account and walks these seven steps
  before anyone else is handed the link.
- **Updates have a signature of their own** (T3.18), which does not wait for the
  Windows one: `07-quality.md` §8 and §11.

Still open:

- The wizard has no "back". Every step is answerable again from the settings
  screen (T2.54), so going back is not lost work, but it is the first thing a
  beta user will ask for.
- A microphone test that only says "hold the key and watch the orb" proves the
  hotkey, not the microphone. A level meter inside the wizard needs the capture
  pipeline running before setup is finished; recorded as T2.53.
- Nothing yet checks that the ten-minute target is met on a real fresh account.
  That is a manual step before the beta goes out: T3.4.
