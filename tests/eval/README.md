# Evaluation suite

Golden commands: a spoken phrase in, the expected route and action out. Added by
**T1.30**, and extended by every feature that adds a command.

Pass condition, from `docs/specs/07-quality.md`: **90% task success** on the
golden set. CI runs it with `SCOUT_EVAL_MODE=recorded`, so no API key is needed
and the result does not drift with the provider; the nightly run (T0.6)
exercises a real provider.

Empty until T1.30. The CI job treats an empty collection as a pass, so the gate
is wired before there is anything to gate.
