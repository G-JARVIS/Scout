# plugins

Built-in plugins, one folder each. Every skill in Scout is a plugin — including
these — so the extension point is exercised constantly instead of rotting. See
[ADR 0005](../docs/adr/0005-plugin-manifests-with-permissions.md).

## Shape

```
plugins/<id>/
  plugin.toml      manifest: tools, risk tiers, permissions, trigger phrases
  main.py          tool functions
  tests/           required for built-in plugins
```

## Planned (F10, Phase 2)

`apps`, `web`, `system`, `dictation`, `screen` (clipboard and screen), `drafts`,
`tasks`, `memory`, `modes`, `files`, `browser`.

## Rules

- Declare the narrowest permissions that work. An ungranted API is **absent**
  from `ctx`, not merely refused.
- Give every tool an honest `risk_tier`. It is a security decision and is
  reviewed as one.
- Add at least two evaluation commands per plugin — one English, one Hinglish.
- Tests are required, with the operating system mocked.

Manifest format and the v1 permission scopes:
[`docs/specs/02-architecture.md`](../docs/specs/02-architecture.md#3-plugin-system).
