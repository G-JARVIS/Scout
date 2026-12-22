# scripts

Developer and release helpers. Nothing here is shipped to users.

| Script | What it does |
| --- | --- |
| `dev-setup.ps1` | Installs every dependency for `core/` and `desktop/`, then reports what is missing |

## Planned

- `download-models.ps1` — fetch speech, voice and wake-word models from pinned URLs and verify SHA-256 (T3.7)
- `bench.ps1` — per-stage latency on the reference laptop (T0.9)
- release helpers for the signed build and the update manifest (T3.20)

PowerShell, because the target platform is Windows. Keep them idempotent: a
second run must be safe.
