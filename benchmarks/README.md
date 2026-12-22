# Benchmarks

Per-stage latency reports from `scripts/bench_latency.py`, committed so one
release can be compared with the one before it without a server.

```powershell
python scripts/bench_latency.py --iterations 20 --write --check
```

A report records the machine it was taken on. `is_reference_laptop` is `false`
in every report here: the budget in `docs/specs/03-command-pipeline.md` §7 is
stated for a Core i5 with 8 GB and no GPU, and until a report comes from that
machine (T0.8) these figures say only that the plumbing is fast, not that the
targets are met.

`latest.json` is overwritten on each run. A release takes its own name, for
example `v0.1.0.json`.
