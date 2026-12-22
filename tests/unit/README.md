# Unit tests

One file per module, mirroring the package path: `core/src/scout/guard/tiers.py`
is tested by `tests/unit/guard/test_tiers.py`. No real audio, no real network,
no real database — everything the module talks to is faked.

The Guard gets a test per risk tier (T0 to T4). Plugins keep their own `tests/`
beside their manifest instead of living here.
