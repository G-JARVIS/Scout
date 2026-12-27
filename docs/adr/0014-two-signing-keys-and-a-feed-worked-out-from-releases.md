# ADR 0014 — Two signing keys, and a feed worked out from the releases

**Status:** Accepted — 2026-12-27

## Context

The design spec asks for a signed updater, a beta and a stable channel, and a small
signed file that can switch off what has already shipped. It says how each looks to
the user, and not who may sign what or where the channels are kept.

Two things were found while building it:

- Tauri signs the installer and not the manifest that points at it. Whoever can change
  the manifest can offer an old installer, properly signed, under a new number.
- The spec rolls a bad release back by publishing the version before it as the latest.
  An updater that accepts a lower version is one that can be made to install any old
  weakness.

## Decision

- **Two keys.** One signs updates and one signs the remote config. Each is in a GitHub
  environment that waits for a person. The config key gets used often and in a hurry,
  and must not be able to make an update.
- **The version is part of the update's signature**, and the app requires it.
- **Scout never installs a lower version.** A bad release is withdrawn from the feed,
  and whoever has it gets the fix under a higher number.
- **The job that builds holds nothing, the job that signs can write nowhere, and the
  job that publishes holds no key.**
- **The feed is worked out from the releases** each time the website is published. A
  prerelease is beta, a release is stable, a draft is offered to nobody. Promoting
  changes a flag on the same files.
- **The shell checks signatures and the core obeys.** The parts to do it come with the
  updater, so the core gains no dependency. It is told in its environment at start-up,
  before any plugin loads, and in a frame afterwards.
- **The remote config can only take away**, and only from a list of names in the code.
  Its serial number has to rise.

## Consequences

- Whoever controls the website can withhold an update or a warning. They cannot make
  one.
- A person approves three times on the way to stable: signing, beta and stable.
- Losing the update key ends automatic updates for everybody. `docs/release/keys.md`
  says how it is kept and changed.
- GitHub sees the internet address of each check. The privacy notice says so.
- The program files inside the installer are not signed for Windows yet, only the
  installer. That is the rest of T3.21.

## Alternatives considered

| Alternative | Why not |
| --- | --- |
| One key for both | Switching off a plugin at midnight would need the key that can replace Scout |
| Signing the whole manifest as well | The version in the signature closes the same gap, and the updater already checks it |
| A list of channels kept in the repository | A second record of what the releases already say, and the two would drift |
| Checking the config in the core | A cryptography library in the core for one small file |
| Allowing a lower version while rolling back | It would have to be allowed before it is known to be needed |
