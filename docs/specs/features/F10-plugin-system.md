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
   shape of a supply-chain attack (LLM03). Approval covers source a person can
   read, so a folder in the user's directory that holds compiled Python
   (`__pycache__`, `.pyc`, `.pyo`) is an error naming the file, and cannot be
   approved. The host compiles `tools.py` from the same bytes it checked, and
   writes no cache.
5. Disabling keeps the folder and the approval but stops loading it. Removing
   deletes the approval and the checksum; the folder is the user's to delete.
6. A manifest that does not validate is reported with the file, the field and
   what was wrong, and the plugin is not loaded. One bad plugin never stops the
   others loading.

**An update changes Scout's own plugins, and does not ask again (T2.57).** The build
writes the digest of each plugin it was made with into the executable. After an update,
a shipped plugin that matches is Scout's next version of it: the approval is carried
over, and one the user turned off stays off. One that asks for a permission it did not
have, or that does not match, is pending like any other. A plugin the user added is
never covered.

**A plugin can be kept off from outside (T3.19).** The signed file in `07-quality.md`
§9 can name a plugin, or some versions of it. It is listed as off with the reason, it
cannot be turned on, and it returns by itself, as the user left it, when it is no
longer named.

## 5. Interfaces

| Direction | Message or tool | Notes |
| --- | --- | --- |
| ← | `plugins.listed` | id, name, version, state (`loaded`, `pending`, `disabled`, `error`), permissions, tool count; on every connection and after a change |
| ← | `plugin.permission.requested` | One for each pending plugin, after the list; on every connection and after a rescan |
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

A tier is the author's word for how much a tool can do, so a plugin the user
installs may not go below what its permissions can do (T2.66):

| Permission | Lowest tier for every tool in the plugin |
| --- | --- |
| `system.power` | T3 |
| `keyboard.type`, `clipboard.read`, `screen.capture`, `browser.automate`, `fs.write` | T2 |

A manifest below it is listed as an error that names the tool and the tier it
needs. The plugins Scout ships are not held to the table: their tiers come from
their own specs and are reviewed with them (`lock_screen` is T1 in F7).

A local plugin runs inside Scout's own process, so its permissions say what it
was written to need and do not confine it. The screen says so in plain words for
every plugin Scout did not ship, and lists each tool with what happens before it
runs.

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

- ~~The design spec does not say where a *shipped* plugin's approval comes
  from.~~ **Settled (T2.6).** The plugins Scout ships with are approved at
  install: the user already approved Scout, and a first run that asked for six
  approvals would train people to click through them. Everything in the user's
  plugin folder is pending until they approve it. Three things keep the two
  apart (T2.55): an installed core takes the shipped plugins from inside its own
  bundle, never from a path worked out from where it was installed; if the two
  folders are ever the same one, it counts as the user's; and an approval
  recorded for a shipped plugin does not cover a folder of that name in the
  user's directory.
- Nothing says what happens to a plugin's data when it is removed. Assumed:
  nothing, in v0.2 — plugins have no storage of their own yet.
- Whether a plugin may declare a *new* permission scope, or only the seventeen
  in `04-security-privacy.md`, is unanswered. Assumed: only those; an unknown
  scope is a manifest error, since a scope the Guard does not know cannot be
  enforced. Scout's own scopes are a different matter: T2.3 added `modes` to
  the list in code because workspace modes (F11) need an API on `ctx` and the
  design spec names no scope for them. The rule stands as written -- a
  third-party plugin still cannot invent one.
- ~~The design spec says a checksum is "recorded at install" but not what to do
  when it changes.~~ The rule in §4.4 is this spec's, and T2.4 implements it:
  the row holds a digest per file as well as one for the folder, so the plugin
  goes back to pending **and the message names the file** that changed.
- ~~What should happen when a user plugin declares a shipped plugin's id.~~
  **Settled (T2.6).** The shipped folder is read first and the user's folder
  cannot claim an id already taken: the approval, the Guard's grants and the
  audit log are all keyed by id, so merging them would mean approving one
  plugin and running another.

Settled in T2.1 to T2.6:

- **`min_core_version` is checked, not just carried.** A plugin written against
  an API this core does not have fails somewhere in the middle of someone's
  command; the manifest is the one place it can say so first. Anything after
  the patch number is ignored, so a plugin that works on `0.2.0` works on
  `0.2.0-rc1`. The core's own version has one source (`scout.version`), because
  a plugin refused for needing a newer core than the one reporting itself is an
  afternoon lost.
- **Approval is the whole declared set or nothing**, and the answer carries the
  `request_id` the core sent. If the manifest changed between the screen and
  the click, the sets no longer match and the approval is refused rather than
  applied: the user would otherwise be approving something they never read.
- **The words belong to the core.** `permission_words` travels with every
  permission list, and the shell renders it. A shell that mapped scopes to
  friendlier sentences of its own could drift from what the Guard enforces,
  which is the one thing an approval screen may not do.
- **An ungranted API is a refusal with a name.** `ctx` has no attribute for a
  scope that was not granted, and the error says which scope is missing instead
  of "AttributeError" -- the message holds a plugin id and a scope and nothing
  else, so it is safe to show (AC7).
- **The settings screen is reached from the tray.** Scout's window is an orb;
  §6 says every path into approving a plugin is a click, so there has to be a
  click to make. The screen also opens itself when the core asks about a
  pending plugin.

Settled in T2.56:

- **The folders are looked at on start; the shell is told when it connects.**
  Discovery happens before the core accepts a connection, so an approved
  plugin works from the first command. The list and the approval requests wait
  for `hello`, because a frame sent before it is dropped. A shell that
  reconnects is sent both again, without another look at the folders: it can
  only approve a plugin with the id of a request it was given.
