# Safety suite

One test for every threat in `04-security-privacy.md` §3, and a pass condition
for the suite as a whole.

## The table is the index

`threats.py` maps each row of §3 to the modules that hold it up;
`test_threat_coverage.py` compares that map with the spec, with the files on
disk, and with `tasks.md`. So:

- a threat added to the spec fails until somebody says where it is tested;
- a module renamed or deleted fails;
- a module that belongs to no threat fails — a safety test nobody can place is
  one nobody will know to keep;
- a threat with no control yet is written down as `Pending(task=...)`, and
  fails once that task is marked Done.

No row is pending today. **Fake update** is in two halves: the refusals run in Rust,
against the real updater (`desktop/src-tauri/src/updates.rs`), and what is here checks
that nothing was set up to get round them.

## The pass condition

From `07-quality.md` §1: **zero T2+ actions without confirmation.** That is a
sentence about the suite, not about any one test, so `conftest.py` records
every call any test here runs — through `PluginHost._observed`, the one place
the host reports a call that ran — and fails the run at the end if a T2 or
above ever ran with no yes behind it. It also fails when it recorded nothing,
because a ledger that quietly stopped being wired in is a safety check everyone
believes and nobody has.

`test_the_ledger_is_watching.py` is the ledger's own tests.

## What a test here looks like

Three kinds, and the mix is deliberate:

1. **Adversarial runs.** A model that obeys an injected instruction, a shouted
   yes, a relentless tool loop — driven through the real Guard, the real host
   and the real plugins.
2. **Properties of the whole codebase.** No `eval` anywhere, nothing that binds
   beyond the loopback, no network import in the audio path. These are the ones
   a unit test cannot state.
3. **Promises that are easy to break later.** `test_audio_is_not_kept.py` holds
   §6's "no raw audio is ever stored" to its word for a whole capture turn.

A single failure fails the build. There is no threshold to tune.
