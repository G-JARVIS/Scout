# ADR 0005 — Plugins as folders with a permission manifest

- **Status:** Accepted
- **Date:** 2026-12-21
- **Source:** `docs/design/scout-design-spec.md` → Key decisions, Plugin system
- **Specs:** `docs/specs/02-architecture.md`, `docs/specs/01-features.md`, `docs/specs/04-security-privacy.md`

## Context

"A new skill is one plugin folder, with no change to the core" is a v1 goal. The
friends in the beta group should be able to add skills, and the team should be
able to add built-in features, without touching the router, the brain or the
Guard.

That creates a problem: arbitrary local code in the same process as the database
key, the API keys and the Guard. The core needs to know, before loading anything,
**what a plugin intends to touch** — and the user needs to see it in words.

Two more needs pull in the same direction:

- The **rule router** needs trigger phrases to match without an AI call.
- The **brain** needs tool descriptions and argument schemas for native function
  calling.

Both are facts about a skill, declared once.

## Decision

Every skill, **including the built-in ones**, is a plugin: a folder containing a
`plugin.toml` manifest, `main.py` with the tool functions, and `tests/` (required
for built-in plugins).

The manifest declares, per plugin: `id`, `name`, `version`, `min_core_version`,
`description`, and the `permissions` it needs. Per tool: `name`, `description`,
`risk_tier`, `undoable`, trigger `phrases`, and typed `params`.

**Permission scopes (v1):** `apps.launch`, `browser.open`, `browser.automate`,
`system.audio`, `system.display`, `system.power`, `clipboard.read`,
`clipboard.write`, `screen.capture`, `keyboard.type`, `fs.read:<folder>`,
`fs.write:<folder>`, `notify`, `net:<domain>`, `memory.read`, `memory.write`,
`tasks`.

- **The granted scopes shape the `ctx` object.** An API the plugin was not granted
  is *absent*, not merely refused — ungranted capability is unreachable, not
  guarded by a check someone can forget.
- **Lifecycle:** discover → validate manifest → show requested permissions → user
  approves → load. The approved subset is stored in
  `plugins.granted_permissions_json`, with the manifest and a SHA-256 recorded at
  install.
- `phrases` feed the rule router; tool `description` and `params` feed the LLM.
- `risk_tier` is what the Guard enforces (ADR 0004). Plugins cannot change Guard
  settings and never call another plugin's API.
- **Isolation:** built-in and reviewed plugins run inside the core in v1.
  Third-party plugins are **off by default**, and from v0.3 run in a separate
  process over JSON-RPC.
- From v0.3 MCP servers appear as plugins, with a user-set risk tier per tool and
  the Guard still checking every call.

## Consequences

**Good**

- One declaration serves three consumers — router, brain and Guard — so they
  cannot disagree about what a tool is.
- Users see a plain list of what a skill wants before it loads.
- Least privilege is structural: unreachable APIs cannot be misused by a bug, by
  an injected instruction, or by a malicious plugin.
- Built-in features use the same path as third-party ones, so the extension point
  is exercised constantly instead of rotting.
- A new skill is a folder and a review, not a core change — the stated goal.

**Bad / costs**

- The manifest format is now an interface. Adding a permission scope or a tool
  field is a versioned change with `min_core_version` implications.
- Manifest validation, permission prompts, scope-to-API mapping and the SDK
  surface are real core code written before any plugin benefits.
- **In v1 a local plugin still runs in-process.** Scopes limit what the SDK hands
  it, not what Python can reach; a determined local plugin can bypass them. This
  is why third-party plugins are off by default and why out-of-process isolation
  is scheduled for v0.3.
- Scope granularity is a judgement call: `net:<domain>` and `fs.read:<folder>` are
  parameterised, while `keyboard.type` is all-or-nothing.
- Users will approve lists without reading them. The prompt wording matters more
  than the mechanism.
- Two plugin APIs may end up coexisting once JSON-RPC isolation lands.

## Alternatives considered

| Alternative | Why not |
| --- | --- |
| Hard-code skills in the core | Fails the extensibility goal; every friend's skill becomes a core pull request. |
| Python entry points / pip packages | Installation pulls arbitrary dependencies and runs setup code before any manifest is seen. A folder can be inspected first. |
| Plugins with no permission model | Every plugin gets everything, including the paths to secrets. Unacceptable with third-party code. |
| Permissions requested at call time only | The user cannot see the shape of a skill before it runs, and prompts arrive mid-task. |
| Guard checks instead of capability shaping | Relies on a check being written at every call site. Absent APIs cannot be forgotten. |
| MCP as the only plugin mechanism | A separate process per skill is heavy for "open an app" on an 8 GB laptop, and MCP has no risk-tier concept. Adopted as an additional source in v0.3 instead. |
| Manifest in JSON or YAML | TOML matches the Python ecosystem and `pyproject.toml`; no strong reason either way, and the choice is cosmetic. |
