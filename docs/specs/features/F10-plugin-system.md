# F10 — Plugin system

> Status: Draft · Release: v0.2 · Priority: P0 · Owner role: IP
> Tasks: T2.1 (manifest schema), T2.2 (host), T2.3 (approval UI), T2.4 (table), T2.5 (phrases and descriptions), T2.6 (third-party off by default)

## 1. Problem

Every new thing Scout can do currently means changing the core. A user who
wants Scout to handle their college portal, or a friend who writes a tool for
their own workflow, has to wait for a release and a review of code they did not
write.

## 2. Scope

**In.** Installing a plugin from a folder: discovering it, validating its
manifest, showing the permissions it asks for, taking the user's approval,
loading it, and listing, disabling and removing it afterwards. A checksum
recorded at install. The settings screen that does this.

**Out.** Process isolation and MCP, which the design spec puts at v0.3 — in
v0.2 reviewed plugins run inside the core. A registry, marketplace or
auto-update: a plugin arrives as a folder the user put there. Signing.

## 3. User stories

- As a user, I want to add a plugin by dropping a folder in, so that Scout can
  do something it did not ship with.
- As a user, I want to see exactly what a plugin may touch before it runs, so
  that I am not agreeing to something I cannot see.
- As a user, I want to turn a plugin off without deleting it, so that I can
  find out whether it is what broke something.
- As a plugin author, I want a manifest error to say which line is wrong, so
  that I am not guessing.

## 4. Behaviour

The loader and the SDK exist from T1.13 and T1.21; this feature is the user's
side of them.

1. Plugins live in `%LOCALAPPDATA%\Scout\plugins\<id>\`. Each folder has
   `plugin.toml` and `tools.py`. The shipped plugins live beside the core and
   are loaded the same way.
2. On start, and when the user asks Scout to rescan, the host discovers folders,
   validates each manifest, and loads the ones already approved. A folder that
   is new is listed as **pending**: it is not loaded, and its phrases do not
   reach the router.
3. Approving a pending plugin shows the permission scopes it declares, one per
   line, in the words of `04-security-privacy.md` rather than the scope
   strings. The user approves the whole set or none of it: a plugin that gets
   half its permissions would fail in ways its author never tested.
4. On approval the host records the SHA-256 of every file in the folder. On a
   later start, a folder whose checksum changed goes back to **pending** with
   the change named, because a plugin that edits itself after approval is the
   shape of a supply-chain attack (LLM03).
5. Disabling keeps the folder and the approval but stops loading it. Removing
   deletes the approval and the checksum; the folder is the user's to delete.
6. A manifest that does not validate is reported with the file, the field and
   what was wrong, and the plugin is not loaded. One bad plugin never stops the
   others loading.

## 5. Interfaces

| Direction | Message or tool | Notes |
| --- | --- | --- |
| ← | `plugins.listed` | id, name, version, state (`loaded`, `pending`, `disabled`, `error`), permissions, tool count |
| → | `plugins.rescan` | Discover folders again |
| → | `plugins.approve` | id, and the exact permission set shown to the user |
| → | `plugins.set_enabled` | id, enabled |
| → | `plugins.remove` | id |
| ← | `plugins.changed` | Sent after any of the above, so the list is never stale |

This feature adds no tools. It is the thing that *loads* tools, and a tool that
could install a plugin would let a model grant itself permissions.

## 6. Risk tier and Guard rules

Not a tool, so it has no tier — and that is the rule rather than an omission:
**no tool may install, approve, enable or remove a plugin.** Every path here
starts with a click in the settings screen. A model that could approve a plugin
could grant itself anything the plugin declares, which is the whole of the
Guard's authority gone in one step (LLM06).

The permissions a plugin declares bound its tools for good: `02-architecture.md`
§4 and ADR 0004 — plugins cannot change Guard settings, and a tool call outside
the granted scopes is refused rather than queued for confirmation.

## 7. Privacy

- The manifest, the approval and the checksum are stored in the encrypted
  database. The code stays in its folder.
- INFO logs the plugin id, version, state and tool count — never the manifest's
  contents, and never anything a tool was called with.
- Nothing about a plugin leaves the device. There is no registry to tell.
- Removing a plugin removes its approval and checksum rows; its past actions
  stay in the audit log, because what Scout did does not stop having happened
  when a plugin is uninstalled.

## 8. Acceptance criteria

- **AC1.** Given a new plugin folder, when Scout starts, then it is listed as
  pending and none of its phrases reach the router.
- **AC2.** Given a pending plugin, when the user approves it, then its tools
  load and its permissions are exactly what the approval screen showed.
- **AC3.** Given an approved plugin, when a file in its folder changes, then on
  the next start it is pending again and the change is named.
- **AC4.** Given an invalid manifest, when Scout loads plugins, then the error
  names the file and field, and every other plugin still loads.
- **AC5.** Given a disabled plugin, when a command matches one of its phrases,
  then nothing runs and Scout says the plugin is off.
- **AC6.** Given any loaded model, when it asks for a tool that would approve or
  install a plugin, then no such tool exists to call.
- **AC7.** Given a plugin that declares a permission the user did not approve,
  when one of its tools is called, then the Guard refuses it.

## 9. Test plan

| Suite | What it covers |
| --- | --- |
| Unit | Manifest validation errors by field; checksum changes; state transitions |
| Integration | Approve, load, call a tool, disable, rescan |
| Evaluation | A loaded plugin's phrases route; a disabled one's do not |
| Safety | No tool can install or approve; a tool outside its scopes is refused |
| Manual | The approval screen's wording against the scope list |

## 10. Performance budget

| Stage | Target | Source |
| --- | --- | --- |
| Discovering and validating 20 plugins | under 300 ms | This spec; start-up is already budgeted at 2 s (`03-command-pipeline.md` §7 has no entry) |
| Checksumming a plugin folder | under 100 ms | This spec |

## 11. Evaluation commands

| Text | Language | Route | Expected tool calls |
| --- | --- | --- | --- |
| open my college portal | en-IN | rule | the plugin's `open_portal` |
| check my attendance | en-IN | llm | the plugin's `attendance` |
| what plugins do i have | en-IN | llm | none, the list is UI |
| turn off the portal plugin | en-IN | llm | none, settings only |
| run the portal sync | en-IN | rule | the plugin's `sync` |
| college portal kholo | hinglish | rule | the plugin's `open_portal` |
| attendance dikhao | hinglish | llm | the plugin's `attendance` |
| portal sync kar do | hinglish | rule | the plugin's `sync` |
| plugin band kar do | hinglish | llm | none, settings only |
| naya plugin install karo | hinglish | llm | none, no such tool |

## 12. Open questions

- The design spec does not say where a *shipped* plugin's approval comes from.
  Assumed: the plugins Scout ships with are approved at install, because the
  user already approved Scout; a first run that asked for six approvals would
  train people to click through them.
- Nothing says what happens to a plugin's data when it is removed. Assumed:
  nothing, in v0.2 — plugins have no storage of their own yet.
- Whether a plugin may declare a *new* permission scope, or only the seventeen
  in `04-security-privacy.md`, is unanswered. Assumed: only those; an unknown
  scope is a manifest error, since a scope the Guard does not know cannot be
  enforced. Scout's own scopes are a different matter: T2.3 added `modes` to
  the list in code because workspace modes (F11) need an API on `ctx` and the
  design spec names no scope for them. The rule stands as written -- a
  third-party plugin still cannot invent one.
- The design spec says a checksum is "recorded at install" but not what to do
  when it changes. The rule in §4.4 is this spec's.
