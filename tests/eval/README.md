# Evaluation suite

Golden commands: a spoken phrase in, the route and the tool calls out. **100 of
them — 60 English, 40 Hinglish** (`07-quality.md` §2), added by **T1.30**, grown
by every feature that adds a command, and brought to 100 under **T2.23**.

Three files and what each is for:

| File | What it holds |
| --- | --- |
| `commands.yaml` | The set itself: what the user says, the expected route, the expected tool calls, the tier |
| `recordings.yaml` | The provider's half of each brain-routed command: the steps a model took |
| `conftest.py` | What a command runs against — the real Guard, the real plugins, the real task and memory capabilities over a temporary database |

And two kinds of check:

- `test_routing.py` — which route a command takes, through the real rule router.
  No model and no audio, so it runs on every commit.
- `test_commands.py` — what happens after the route: the tools that run, in
  order, with their arguments validated by the manifest and their tiers
  enforced by the Guard. A T2-or-above call must have been confirmed before it
  ran.

## Recorded and live

`SCOUT_EVAL_MODE` picks which half of §1 is being measured, and the default is
`recorded`.

- **recorded** (CI, every pull request): the model's steps come from
  `recordings.yaml`. Deterministic, no API key, and a failure means *Scout*
  changed.
- **live** (`nightly-eval.yml`, nightly): the real provider chooses the tools.
  A failure means the *model* changed — it started refusing a prompt, or picked
  a different tool.

A recording is written by hand, and that is honest about what it proves: it
carries no evidence that a model would really answer that way, which is exactly
why the live run exists. What the recorded run proves is everything on Scout's
side of the line — the Guard's tier, the confirmation, the argument validation,
the tool running and the audit row behind it.

Pass condition, from `07-quality.md`: **90% task success** on the golden set.
The CI job treats an empty collection as a pass, so the gate was wired before
there was anything to gate.

## Known gaps

`test_routing.py` names, as expected failures, the rule rows no phrase reaches
yet (T2.42). The list only shortens: a row that starts routing fails until it
leaves the list. The 18 rows T2.23 added come from the feature specs' own §11
tables rather than from daily use, which T2.50 replaces.
