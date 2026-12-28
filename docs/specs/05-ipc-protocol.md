# 05 — IPC protocol (core ↔ UI)

Derived from `docs/design/scout-design-spec.md` (System architecture →
Connection between them; the orb states and Guard outcomes it implies).

The design spec fixes four things: **WebSocket on 127.0.0.1**, a **random port**,
a **per-launch secret token**, **origin rejection**, and **typed JSON validated on
both sides**. It does not enumerate the messages. Everything below is the
protocol this project adopts to satisfy those constraints; the derivations are
marked, and what remains undecided is listed under Open questions.

## 1. Transport

| Property | Value |
| --- | --- |
| Scheme | `ws://127.0.0.1:<port>/ipc` |
| Bind address | `127.0.0.1` only — never `0.0.0.0`, never a named interface |
| Port | Ephemeral, chosen by the OS at core start (bind to port 0) |
| Encoding | UTF-8 JSON, one message per frame |
| Validation | Pydantic v2 in the core; a schema parse at the boundary in the shell |
| Max frame | 1 MiB; a larger frame closes the connection with `4413` |
| Concurrent clients | 1 (the shell). A second connection is rejected with `4409`, and so is one that arrives while eight are waiting to say `hello` |

An unknown `type`, a frame that fails validation, or any message before a
successful handshake closes the connection — the core never guesses.

## 2. Handshake

The shell owns the token; the core owns the port. The token never touches disk.

```
1. Shell generates a 32-byte random token, hex-encoded.
2. Shell starts the core sidecar with SCOUT_IPC_TOKEN=<token> in its environment.
3. Core binds 127.0.0.1:0, then writes one line to stdout:
      SCOUT_IPC_PORT=<port>
4. Shell reads the port and connects to ws://127.0.0.1:<port>/ipc
5. Shell sends `hello` as the first frame. Nothing else is accepted first.
6. Core compares the token in constant time:
      match   -> replies `hello.ok`, the connection is open
      no match-> closes with 4401, logs the attempt, does not say why
7. Both sides check `protocol` major version. A mismatch closes with 4426.
```

Rules:

- The token is valid for **one launch of the core**. Restarting the core — including
  the shell's crash-restart — means a new token and a new port.
- The core rejects any connection whose `Origin` header is present and is not
  the shell's own, before reading a frame. The shell connects from its web view,
  so it does send one: `http://tauri.localhost`, which is where Tauri serves an
  installed interface on Windows. A core run from a checkout also accepts the
  development server, `http://localhost:1420`; a built core does not. Origins are
  compared whole, never by prefix or pattern (T2.55).
- The accepted `hello` is handed to the core after `hello.ok` is sent. It is what
  the start-up briefing and `setup.status` wait for.
- The core accepts the handshake for **5 s** after the first connection; after
  that it closes with `4408`.
- The core takes the token out of its environment as it reads it, so a program
  Scout starts is not given a copy.
- The token is never logged, never written to `config.toml`, never placed in a
  URL or query string.

### Close codes

| Code | Meaning |
| --- | --- |
| 4401 | Bad or missing token |
| 4408 | Handshake timed out |
| 4409 | A client is already connected |
| 4413 | Frame too large |
| 4426 | Protocol major version mismatch |
| 1001 | Core is shutting down |

## 3. Envelope

Every frame, both directions:

```json
{
  "protocol": "1.0",
  "id": "b2f1c0d6-3a4e-4f7a-9a1c-0d8f6b2e5a11",
  "ts": "2026-12-21T09:14:02.481Z",
  "type": "state.changed",
  "corr_id": null,
  "payload": {}
}
```

| Field | Type | Notes |
| --- | --- | --- |
| `protocol` | string | `MAJOR.MINOR`. Major must match on both sides. |
| `id` | UUID string | Unique per message. |
| `ts` | ISO 8601 UTC, millisecond precision | Sender's clock. |
| `type` | string | One of the names below. Unknown → close. |
| `corr_id` | UUID string or null | The `id` this message answers, for request/response pairs. |
| `payload` | object | Typed per `type`. Never `null`; use `{}`. |

Direction in the tables below: **→** shell to core, **←** core to shell.

## 4. Handshake and lifecycle messages

### `hello` →

| Field | Type | Notes |
| --- | --- | --- |
| `token` | string | Hex token from `SCOUT_IPC_TOKEN`. |
| `client` | string | `"desktop-shell"`. |
| `client_version` | string | Shell semver. |

```json
{"protocol":"1.0","id":"8a1...","ts":"2026-12-21T09:14:00.100Z","type":"hello","corr_id":null,
 "payload":{"token":"9f3c...","client":"desktop-shell","client_version":"0.1.0"}}
```

### `hello.ok` ←

| Field | Type | Notes |
| --- | --- | --- |
| `core_version` | string | Core semver. |
| `profile_name` | string | `profile.display_name`. |
| `state` | enum | Current orb state (§5). |
| `mode` | string or null | Active mode name. |
| `offline` | boolean | The offline switch is on: the model and speech are both on this laptop (F22). |
| `muted` | boolean | Hard mute state. |

```json
{"protocol":"1.0","id":"4c7...","ts":"2026-12-21T09:14:00.140Z","type":"hello.ok","corr_id":"8a1...",
 "payload":{"core_version":"0.1.0","profile_name":"Gandharva","state":"idle","mode":null,"offline":false,"muted":false}}
```

### `ping` → / `pong` ←

Empty payload. Every 15 s from the shell; no `pong` within 5 s means the shell
reconnects.

### `shutdown` ←

| Field | Type | Notes |
| --- | --- | --- |
| `reason` | enum | `user`, `update`, `fatal`. |

## 5. State and capture

### `state.changed` ←

| Field | Type | Notes |
| --- | --- | --- |
| `state` | enum | `idle`, `listening`, `transcribing`, `thinking`, `confirming`, `acting`, `speaking`. |
| `session_id` | UUID or null | The session this state belongs to. |
| `level` | number or null | 0.0–1.0, how loud it is: the microphone while `listening`, Scout's voice while `speaking`, null otherwise. The state is repeated with a new level 20 times a second; two digits. |

```json
{"protocol":"1.0","id":"a19...","ts":"2026-12-21T09:14:03.002Z","type":"state.changed","corr_id":null,
 "payload":{"state":"listening","session_id":"d41...","level":0.42}}
```

### `capture.start` →

| Field | Type | Notes |
| --- | --- | --- |
| `trigger` | enum | `hotkey`, `wake_word`, `ui`. |
| `dictation` | boolean | True selects the dictation route. |

### `capture.stop` →

| Field | Type | Notes |
| --- | --- | --- |
| `reason` | enum | `hotkey_released`, `ui`. |

Silence and the 30 s limit are detected in the core, not the shell.

### `cancel` →

| Field | Type | Notes |
| --- | --- | --- |
| `session_id` | UUID or null | Null cancels whatever is in flight. |
| `source` | enum | `escape`, `voice`, `ui`. |

### `mic.mute` →

| Field | Type | Notes |
| --- | --- | --- |
| `muted` | boolean | Hard mute: capture and wake word both stop. |

## 6. Transcription and commands

### `transcript.partial` ←

| Field | Type | Notes |
| --- | --- | --- |
| `session_id` | UUID | |
| `text` | string | Partial text so far. |

### `transcript.final` ←

| Field | Type | Notes |
| --- | --- | --- |
| `session_id` | UUID | |
| `command_id` | UUID | The `commands` row. |
| `text` | string | Final transcript. |
| `language` | enum | `en-IN`, `hi-IN`, `hinglish`. |
| `confidence` | number | 0.0–1.0. |
| `stt_ms` | integer | Transcription time. |

```json
{"protocol":"1.0","id":"7b3...","ts":"2026-12-21T09:14:03.930Z","type":"transcript.final","corr_id":null,
 "payload":{"session_id":"d41...","command_id":"c90...","text":"volume 30","language":"en-IN","confidence":0.94,"stt_ms":780}}
```

### `command.submit` →

| Field | Type | Notes |
| --- | --- | --- |
| `text` | string | 1–2000 chars, from the Ctrl+Space box. |
| `session_id` | UUID or null | Null starts a new session. |

### `command.routed` ←

| Field | Type | Notes |
| --- | --- | --- |
| `command_id` | UUID | |
| `route` | enum | `rule`, `llm`, `dictation`, `panel`. `panel` is a click in one of Scout's screens, which runs as a turn like anything else (T2.43). |
| `intent` | string or null | Matched intent for the rule route. |
| `confidence` | number or null | Router confidence. |

### `command.finished` ←

| Field | Type | Notes |
| --- | --- | --- |
| `command_id` | UUID | |
| `status` | enum | `ok`, `failed`, `cancelled`, `refused`. |
| `total_ms` | integer | End to end. |
| `steps` | integer | Agent-loop steps used, 0 on the rule route. |

### `reply.text` ←

| Field | Type | Notes |
| --- | --- | --- |
| `command_id` | UUID | |
| `text` | string | What Scout says. |
| `spoken` | boolean | False when muted or TTS is off. |

### `clarification.requested` ←

One question only; the session stays open.

| Field | Type | Notes |
| --- | --- | --- |
| `command_id` | UUID | |
| `question` | string | |

### `clarification.answered` →

| Field | Type | Notes |
| --- | --- | --- |
| `command_id` | UUID | |
| `answer` | string | |

### `tts.state` ←

| Field | Type | Notes |
| --- | --- | --- |
| `playing` | boolean | |
| `command_id` | UUID or null | |

## 7. Guard and actions

### `confirmation.requested` ←

| Field | Type | Notes |
| --- | --- | --- |
| `confirmation_id` | UUID | Echoed back in the answer. |
| `command_id` | UUID | |
| `plugin_id` | string | |
| `tool` | string | |
| `summary` | string | The question, naming the action: "Open https://example.com?". Built by the core from the tool's `ask` line in its manifest, with slots filled from the masked arguments; a tool with no `ask` is named by plugin and tool. Never the Guard's rule, which reads the same for every action. The panel also shows `plugin_id` and `tool`, so a plugin's own wording is never the only account of what will run. |
| `risk_tier` | integer | 0–3. Below 2 only for a tool that reaches outside Scout, in a turn that involved untrusted content (ADR 0010). |
| `accepts` | array of enum | Allowed kinds: `voice`, `click`, `typed`. |
| `args_preview` | object | The arguments, with every parameter the manifest marks `sensitive` replaced by `***` (ADR 0009, T2.37). A disclosure's preview carries `to`, `source`, `characters`, `masked`, `preview`, and for a picture `image` (its path in the cache folder) and `image_bytes`. |
| `untrusted` | boolean | True when this turn involved untrusted content. |
| `reason` | string or null | Why the Guard asked: "Scout always asks before it does something like this.". A second line under the question. Null for a disclosure, whose summary already says it. |

```json
{"protocol":"1.0","id":"e02...","ts":"2026-12-21T09:14:05.110Z","type":"confirmation.requested","corr_id":null,
 "payload":{"confirmation_id":"f77...","command_id":"c90...","plugin_id":"files","tool":"move",
            "summary":"Move 3 files to D:\\Archive","risk_tier":2,"accepts":["click","voice"],
            "args_preview":{"count":3,"destination":"D:\\Archive"},"untrusted":true,
            "reason":"Scout read web for this, so only a click or a typed yes counts."}}
```

### `confirmation.answered` →

| Field | Type | Notes |
| --- | --- | --- |
| `confirmation_id` | UUID | |
| `granted` | boolean | |
| `kind` | enum | `voice`, `click`, `typed`. Must be in `accepts`, and the core checks it **twice**: at this boundary, where a `granted` frame naming a kind the verdict does not accept is dropped and the confirmation stays open (T2.52), and again before the call runs, where it is refused and recorded as a denial (T2.22). A `granted: false` frame is honoured whatever kind it names -- a refusal is never the dangerous direction, and dropping it would leave the action waiting out its timeout. |
| `typed_text` | string or null | Required when `kind` is `typed`. A granted answer must hold the word `yes`, ignoring case and surrounding spaces; for anything else the core drops the frame and the confirmation stays open. |

### `action.started` ←

Sent before a tool runs. A call that never ran, because it was refused or denied,
is announced and finished at once, so that every row of the log arrives the same
way.

| Field | Type | Notes |
| --- | --- | --- |
| `action_id` | UUID | The `actions` row. |
| `command_id` | UUID | |
| `seq` | integer | The order the call began in, from 1. |
| `plugin_id` | string | |
| `tool` | string | |
| `args` | object | As the row stores them: sensitive values are `***`. |
| `risk_tier` | integer | 0–4. |

### `action.finished` ←

| Field | Type | Notes |
| --- | --- | --- |
| `action_id` | UUID | |
| `status` | enum | `ok`, `failed`, `refused`, `undone`. |
| `confirmation` | enum | `none`, `voice`, `click`, `typed`, `denied`. |
| `undoable` | boolean | True when the action can be taken back. |
| `error` | string or null | The code the row keeps, such as `not_found`. Never a stack trace. |
| `duration_ms` | integer | |

```json
{"protocol":"1.0","id":"11d...","ts":"2026-12-21T09:14:05.602Z","type":"action.finished","corr_id":null,
 "payload":{"action_id":"ab4...","status":"ok","confirmation":"click","undoable":true,"error":null,"duration_ms":180}}
```

### `action.undo` →

| Field | Type | Notes |
| --- | --- | --- |
| `action_id` | UUID | Must be `undoable` and `ok`. |

The core makes the undoing call as a turn of its own, through the Guard at that
tool's tier, so it has an `action.started` and `action.finished` like any other.
When it has worked, a second `action.finished` names the **first** action with
`status: "undone"`. The stored row is not changed (ADR 0013). An action that cannot
be undone is answered with an `error` whose code is `not_undoable`.

### `actions.verify` →

Empty payload. Check the audit chain (ADR 0009, ADR 0012).

### `actions.verified` ←

`corr_id` is the `actions.verify` message's `id`.

| Field | Type | Notes |
| --- | --- | --- |
| `checked` | integer | How many rows were read. |
| `ok` | boolean | True when `problems` is empty. |
| `problems` | array of object | `action_id` (UUID or null) and `problem` (one sentence), in the order of the log. Null when the problem is with the log as a whole. At most 50. |

## 8. Plugins, modes, settings

### `plugin.permission.requested` ←

Sent for each plugin waiting for approval, when a connection opens and after a
rescan. A later request for the same plugin replaces the one before it.

| Field | Type | Notes |
| --- | --- | --- |
| `request_id` | UUID | |
| `plugin_id` | string | |
| `name` | string | |
| `version` | string | |
| `source` | enum | `builtin`, `local`, `registry`. |
| `permissions` | array of string | Scopes from the manifest. |
| `permission_words` | array of string | The same scopes, one sentence each, in the words of `04-security-privacy.md`. The shell shows these and never the scope strings (T2.3). |
| `tools` | array of object | `{name, description, risk_tier}`. |

### `plugin.permission.answered` →

| Field | Type | Notes |
| --- | --- | --- |
| `request_id` | UUID | |
| `granted` | boolean | |
| `permissions` | array of string | The subset the user approved. |

### `plugin.state.changed` ←

| Field | Type | Notes |
| --- | --- | --- |
| `plugin_id` | string | |
| `enabled` | boolean | |
| `reason` | enum or null | `user`, `kill_switch`, `load_failed`, `version_mismatch`. |

### `plugins.listed` ←

Every plugin the core found, in the order it found them: shipped first, then
the user's. Sent when a connection opens and after anything changes the list,
so the settings screen never has to ask for it.

| Field | Type | Notes |
| --- | --- | --- |
| `plugins` | array of object | One row per folder. |

Each row: `plugin_id`, `name`, `version`, `source` (`builtin`, `local`,
`registry`), `state` (`loaded`, `pending`, `disabled`, `error`), `permissions`,
`permission_words`, `tools` (a count), `declared` (each tool's name, description
and tier, for the approval screen), and `problem` — why it is not loaded, in
words meant for the user, or null.

### `plugins.rescan` →

No payload. Look at the plugin folders again, for a user who has just dropped
one in.

### `plugins.set_enabled` →

| Field | Type | Notes |
| --- | --- | --- |
| `plugin_id` | string | |
| `enabled` | boolean | Off keeps the approval and the checksum (F10 §4.5). |

### `plugins.remove` →

| Field | Type | Notes |
| --- | --- | --- |
| `plugin_id` | string | Forgets the approval; the folder is the user's to delete. |

There is deliberately no `plugins.install` or `plugins.approve` from a tool:
every path into these four is a click in the settings screen (F10 §6).

### `mode.activate` →

| Field | Type | Notes |
| --- | --- | --- |
| `mode` | string or null | Mode name; null leaves the current mode. |

### `mode.changed` ←

| Field | Type | Notes |
| --- | --- | --- |
| `mode` | string or null | |
| `allowed_tools` | array of string or null | Null means the default set. |

### `settings.set` →

| Field | Type | Notes |
| --- | --- | --- |
| `key` | string | One of the keys in `settings.listed`, `provider.<kind>` or `profile.language`. |
| `value` | any JSON | Validated against that key's schema. For `provider.<kind>` it is `{"model", "address"}`. |

A change the core refuses is answered with `error`, code `setting_refused`, whose
`corr_id` is the id of this frame, and nothing is stored.

Secrets are **never** sent over IPC. A provider key is written by the shell
straight to Windows Credential Manager; IPC carries only `secret_ref`.

### `settings.listed` ←

Sent when the shell connects, after every change, and after `setup.refresh`.

| Field | Type | Notes |
| --- | --- | --- |
| `settings` | array of `{key, value, applies}` | Every setting with a control, as it is now. `applies` is `now` or `next_start`. |
| `providers` | array of `{kind, model, address, has_key, needs_key, supported}` | `has_key` is whether Credential Manager holds one, and never any part of it. |

### `remote.config` →

| Field | Type | Notes |
| --- | --- | --- |
| `config` | string | The text of the signed file on the website (`07-quality.md` §9). At most 16,000 characters. |

Sent when the file changed while Scout was running. The shell has checked its
signature. What it held at start-up is in the core's environment instead, as
`SCOUT_REMOTE_CONFIG`, so that a blocked plugin never loads. Text the core cannot
read changes everything back to the defaults, which block nothing.

### `settings.changed` ←

| Field | Type | Notes |
| --- | --- | --- |
| `key` | string | |
| `value` | any JSON | Masked for sensitive keys. |

Which store a key is written to depends on the key, and the core decides
(`scout/setup.py`): a field of `Settings` goes to `config.toml`, a
`profile.*` key to the single profile row, a `retention.*` key to the `settings`
table, and a `provider.*` key to its row in `providers`. Anything else is **refused**
rather than stored -- the set of keys the shell can reach is a boundary, not a
convenience. It is the list in `scout/preferences.py`, so a limit such as `max_steps`
is not in it.

The core also sends `suggestions` when a shell connects, so that its switch shows
what is so (F21), and with it `wake_word`, `mic.muted` and `wake_word.state` (F1
§4.8). The last two are not settings and cannot be set with `settings.set`: they are
what the microphone is doing, sent again whenever it changes.

`offline` = `true` is the one that can be turned down for a reason outside the
frame. The core looks for a model in Ollama first; when there is none it changes
nothing, sends `error` with `provider_unavailable` and no `command_id`, and no
`settings.changed`.

### `provider.changed` ←

Sent when the shell connects, and when a setting or a new key changes what the
core uses (F22 §4.7). A turn that was running is cancelled first, because it holds
the provider it began with.

| Field | Type | Notes |
| --- | --- | --- |
| `name` | string or null | As the preview before sharing a screen names it. Null when no model is set up |
| `local` | boolean | The model runs on this laptop. An Ollama at another address does not |
| `speech_local` | boolean | Speech is transcribed on this laptop |
| `offline` | boolean | The switch is on |
| `note` | string or null | A warning to show, such as too little memory |

### First-run setup (T2.41)

`07-quality.md` §12's seven steps need three messages that no other screen
uses. The wizard itself is the shell's; what the core owns is the answer to
"what is still missing", because only the core can see all three stores and the
models folder.

#### `setup.status` ←

Sent when the shell connects, and again after `setup.refresh`, `settings.set`
or `models.ready`.

| Field | Type | Notes |
| --- | --- | --- |
| `remaining` | array of enum | `name`, `provider`, `models`, `privacy`, `demo`, in the order §12 puts them. Empty when setup is finished. |
| `display_name` | string | Empty until step 2. |
| `provider` | string or null | `settings.provider`. |
| `has_key` | boolean | Whether Credential Manager holds a key for that provider. A fact about the keyring, never a key. |
| `offline` | boolean | The provider needs no key because it runs here. |
| `models_missing` | array of string | Entries of `models.toml` not installed, or installed wrongly. |
| `models_total` | integer | How many the app needs. |
| `completed_version` | string or null | The version that last finished the wizard. |

`remaining` is computed from what is missing now, not from a "seen the wizard"
flag: a key the user removed puts `provider` back, which is the only screen
that can explain why Scout stopped answering.

#### `mic.test` → / `mic.level` ←

The microphone test in setup (T3.31). `mic.test {"on": true}` starts it and
`{"on": false}` stops it. While it runs the core sends `mic.level`
`{"level": 0.4, "running": true, "problem": null}` about twenty times a second, and one with
`running` false when it ends: stopped, muted, unopenable, or after 20 seconds. Each frame of
sound is measured and dropped.

#### `setup.refresh` → / `setup.completed` →

Both carry `{}`. `setup.refresh` asks for `setup.status` again -- the shell
needs it because a provider key goes **straight to Credential Manager** and
never over IPC, so the core cannot know one was stored until it looks.
`setup.completed` records that the privacy screen was read and the demo
command run: the two steps that leave no trace to detect afterwards.

#### `models.ensure` → / `models.progress` ← / `models.ready` ←

`models.ensure` carries `{}` and downloads whatever `models.toml` pins and this
machine does not have (§10: pinned URLs, SHA-256 checked, nothing unverified
installed).

`models.progress` ←

| Field | Type | Notes |
| --- | --- | --- |
| `name` | string | The entry being fetched. |
| `done_bytes` | integer | Bytes written so far. |
| `total_bytes` | integer | The size `models.toml` pins -- not the length the server announced. |
| `index`, `of` | integer | Which model of how many. |

`models.ready` ←

| Field | Type | Notes |
| --- | --- | --- |
| `installed` | array of string | Fetched and verified in this run. |
| `still_missing` | array of string | Not installed when the run ended. |
| `error` | string or null | One sentence naming the model and what went wrong. |

## 9. Panel data (request/response)

### `query` →

| Field | Type | Notes |
| --- | --- | --- |
| `resource` | enum | `actions`, `commands`, `memories`, `tasks`, `plugins`, `metrics`, `providers`. |
| `filter` | object | Resource-specific; validated per resource. |
| `limit` | integer | 1–200, default 50. |
| `cursor` | string or null | Opaque. |

### `query.result` ←

`corr_id` is the `query` message's `id`.

| Field | Type | Notes |
| --- | --- | --- |
| `resource` | enum | Echoed. |
| `rows` | array of object | Shape per resource; sensitive fields masked. |
| `next_cursor` | string or null | |

The core answers two of these: `actions` and `metrics`.

**`actions`** (T3.2). Rows are newest first.

| Filter | Notes |
| --- | --- |
| `status` | `ok`, `failed`, `refused` or `undone`, as the row is shown |
| `plugin_id` | One plugin |
| `day` | `YYYY-MM-DD`, a day in the user's time zone |

| Row field | Type | Notes |
| --- | --- | --- |
| `action_id`, `command_id` | UUID | |
| `created_at` | timestamp | UTC |
| `plugin_id`, `tool` | string | |
| `args` | object | Masked |
| `risk_tier` | integer | |
| `confirmation` | enum | As `action.finished` |
| `status` | enum | As shown: `undone` when a later row took it back |
| `error` | string or null | |
| `undoable` | boolean | It can be taken back now. The undo data itself is never sent |
| `undoes` | UUID or null | The action this row took back |

**`metrics`** (T3.16). `filter.days` is from 1 to 90, and 30 without it. `limit` and
`cursor` are not used. There are three kinds of row:

| `kind` | Fields |
| --- | --- |
| `day` | `day`, `commands`, `ok`, `avg_total_ms`, `tokens`. Every day of the span, oldest first |
| `route` | `days` (1, 7 or 30), `route`, `median_ms`, and `commands`, how many it was worked out from |
| `budget` | `tokens`, what today may cost |

A filter or a cursor the core does not know is answered with an `error`.

### `mutate` →

| Field | Type | Notes |
| --- | --- | --- |
| `resource` | enum | `memories`, `tasks`, `plugins`, `providers`. |
| `op` | enum | `create`, `update`, `delete`. |
| `id` | string or null | Null for `create`. |
| `data` | object | Validated per resource. |

### `mutate.result` ←

| Field | Type | Notes |
| --- | --- | --- |
| `ok` | boolean | |
| `id` | string or null | |
| `error` | string or null | |

### `data.export` → / `data.erase` →

| Field | Type | Notes |
| --- | --- | --- |
| `scope` | enum | `all` for export; `all`, `last_hour`, `memories` for erase. |
| `confirm_text` | string | Required for `data.erase`, must equal `DELETE`. |
| `keys` | boolean | `data.erase` with `all`: the provider keys in Credential Manager too. The shell asks the user; false when left out. |

`data.export` answers with `data.export.ready` carrying `path` (the JSON zip) and
`bytes`. The zip is written to the user's Downloads folder and is theirs from
then on: Scout never deletes it.

`data.erase` answers with `data.erased`.

### `data.erased` ←

| Field | Type | Notes |
| --- | --- | --- |
| `scope` | enum | As asked. |
| `left` | array of string | Files and entries that could not be removed, by name. |

With `all` it is followed by `shutdown` (`reason: user`) and the core stops: a
file that is open cannot be deleted on Windows, so the database and the log go
as it closes. The shell starts a new core, and that is a first start. If the rows
could not be deleted, `error` is sent instead and the core carries on (T2.72).

## 10. Notifications and errors

### `reminder.fired` ←

| Field | Type | Notes |
| --- | --- | --- |
| `task_id` | UUID | |
| `title` | string | |
| `remind_at` | ISO 8601 | |
| `late` | boolean | Its time passed while Scout was not running, or while no shell was connected (F14 §4.5). |

### `tasks.listed` ←

Sent when the list changes and once per connection, so the panel never has to
ask. `tasks` is an array of `{ task_id, title, remind_at, status }`;
`remind_at` is null where the task has no reminder, and `status` is `open`,
`done` or `cancelled`.

### `tasks.updated` →

| Field | Type | Notes |
| --- | --- | --- |
| `task_id` | UUID | |
| `status` | `done` or `cancelled` | The panel's two buttons. Answered with a fresh `tasks.listed`. |

### `memories.listed` ←

Sent when the set changes and once per connection, so the memory panel never
has to ask (F15 §7). `memories` is an array of
`{ memory_id, content, kind, importance, pinned, created_at }`; `kind` is
`fact`, `preference`, `note` or `episode`, and `importance` is 1 to 5. The
whole set, not the top five: the panel is where the user sees everything.

### `memory.proposed` ←

| Field | Type | Notes |
| --- | --- | --- |
| `proposal_id` | UUID | |
| `content` | string | The line, in the words that would be saved. |
| `kind` | enum | As above. |
| `source` | string? | What Scout had read when it came to propose this, such as `clipboard`. Shown beside the line (F15 AC6). |

Nothing is written until the answer comes back, and a proposal nobody answers
is never saved (F15 §4.2). A line that may not be saved at all -- a credential
-- is never proposed, so there is no question whose yes would be refused.

### `memory.approved` →

| Field | Type | Notes |
| --- | --- | --- |
| `proposal_id` | UUID | |
| `approved` | boolean | False drops the proposal and saves nothing. |

### `memories.updated` →

| Field | Type | Notes |
| --- | --- | --- |
| `memory_id` | UUID | |
| `op` | enum | `edit`, `pin`, `unpin`, `forget`. |
| `content` | string or null | The new line; only for `edit`, at most 500 characters. |

`forget` runs the `memory` plugin's own tool, so a click is recorded on the
`panel` route and appended to the audit chain like a spoken "forget that"
(T2.43). `edit`, `pin` and `unpin` have no tool at all, deliberately: there is
nothing the brain may do to a memory except read it. Answered with a fresh
`memories.listed`.

### `memories.forget_recent` →

| Field | Type | Notes |
| --- | --- | --- |
| `minutes` | integer | 1 to 1440, default 60. The window the panel said it would forget. |

"Forget the last hour" as a button (F15 §4.5). The window travels with the
frame rather than being assumed, because the panel tells the user what it is
about to do and the two have to agree.

### `briefing.ready` ←

The start-up briefing (`F16-startup-briefing.md`). Sent once per run, when the
shell first connects, and never in answer to a request: a briefing that could
be asked for is a way to make Scout talk at a chosen moment.

| Field | Type | Notes |
| --- | --- | --- |
| `lines` | array | In the order they are read. |
| `lines[].kind` | string | `greeting`, `tasks`, `reminders` or `nothing`. |
| `lines[].text` | string | Composed by the core; the shell shows it as it is. |
| `spoken` | boolean | False when `settings.briefing` is `silent`, so the shell can say "shown, not spoken". |

Nothing is sent at all when the setting is `off`.

### `briefing.dismissed` →

The user cut it off: a click, a key, or a command typed instead. Carries no
fields — there is only ever one briefing, and it is the current one. The core
stops the speech; the shell takes the banner away without waiting.

### `draft.ready` ←

The whole of what Scout is about to deliver, sent right after the
`confirmation.requested` it belongs to (`F13-drafts.md` §5, T2.38). It exists
because two surfaces want opposite things of the same argument: ADR 0009 masks
a sensitive argument wherever it is written down, which since T2.37 includes
`args_preview`, while F13 §6 wants the draft shown whole before it is
delivered. So `args_preview.text` is `***` and the draft travels here.

| Field | Type | Notes |
| --- | --- | --- |
| `confirmation_id` | UUID | The question this is the text for. The shell drops the draft when that question is answered. |
| `text` | string | The draft, whole and untruncated. |
| `destination` | `clipboard` or `window` | Where it goes on a yes. `window` means it will be typed. |

Sent only for `drafts.write_draft`. Never written to the audit log or the
database, and never logged at any level: it is read once and dropped.

### `suggestion.offered` ←

| Field | Type | Notes |
| --- | --- | --- |
| `suggestion_id` | UUID | |
| `command_id` | UUID | |
| `text` | string | At most one per command. |

### `suggestion.answered` →

| Field | Type | Notes |
| --- | --- | --- |
| `suggestion_id` | UUID | |
| `accepted` | boolean | Silence is not sent — it is recorded as `null` by the core. |

### `metrics.updated` ←

| Field | Type | Notes |
| --- | --- | --- |
| `day` | string | `YYYY-MM-DD`. |
| `commands` | integer | |
| `ok` | integer | |
| `avg_total_ms` | integer or null | |
| `tokens` | integer | |

### `error` ←

| Field | Type | Notes |
| --- | --- | --- |
| `code` | string | Stable, machine-readable: `provider_unavailable`, `budget_exceeded`, `mic_unavailable`, `plugin_timeout`, `admin_window_blocked`, `model_missing`, `db_locked`, `not_undoable`, `bad_query`, `setting_refused`, `internal`. |
| `message` | string | One user-facing sentence. No stack traces, no paths outside the Scout folders, no secrets. |
| `command_id` | UUID or null | |
| `retryable` | boolean | |

```json
{"protocol":"1.0","id":"c55...","ts":"2026-12-21T09:15:41.002Z","type":"error","corr_id":null,
 "payload":{"code":"admin_window_blocked","message":"That window runs as administrator, so I can't type into it.",
            "command_id":"c90...","retryable":false}}
```

## 11. Message index

| Type | Direction |
| --- | --- |
| `hello` | → |
| `hello.ok` | ← |
| `ping` / `pong` | → / ← |
| `shutdown` | ← |
| `state.changed` | ← |
| `capture.start`, `capture.stop`, `cancel`, `mic.mute` | → |
| `transcript.partial`, `transcript.final` | ← |
| `command.submit`, `clarification.answered` | → |
| `command.routed`, `command.finished`, `reply.text`, `clarification.requested`, `tts.state` | ← |
| `confirmation.requested`, `action.started`, `action.finished` | ← |
| `confirmation.answered`, `action.undo`, `actions.verify` | → |
| `actions.verified` | ← |
| `plugin.permission.requested`, `plugin.state.changed`, `plugins.listed` | ← |
| `plugin.permission.answered`, `plugins.rescan`, `plugins.set_enabled`, `plugins.remove`, `mode.activate`, `settings.set`, `remote.config` | → |
| `mode.changed`, `settings.listed`, `settings.changed`, `provider.changed` | ← |
| `query`, `mutate`, `data.export`, `data.erase` | → |
| `query.result`, `mutate.result`, `data.export.ready`, `data.erased` | ← |
| `reminder.fired`, `tasks.listed`, `suggestion.offered`, `metrics.updated`, `error` | ← |
| `memories.listed`, `memory.proposed` | ← |
| `memory.approved`, `memories.updated`, `memories.forget_recent` | → |
| `briefing.ready`, `draft.ready` | ← |
| `suggestion.answered`, `tasks.updated`, `briefing.dismissed` | → |
| `setup.status`, `models.progress`, `models.ready`, `mic.level` | ← |
| `modes.listed` | ← |
| `modes.saved`, `modes.deleted` | → |
| `setup.refresh`, `setup.completed`, `models.ensure`, `mic.test` | → |

## Open questions

- **Nothing tells the shell the microphone state changed.** `hello.ok` carries
  `muted` at connect and `mic.mute` goes shell → core, but there is no
  core → shell message for it. A hard mute the core applied on its own (F4's
  mute, a policy, or a second shell) would leave the orb showing an unmuted
  microphone. Either `state.changed` gains `muted`, or there is a `mic.state`
  message. Found while building the orb (T1.26).

- ~~**Schema sharing.**~~ **Decided (T0.14).** The core's Pydantic models are the
  definition; `desktop/src/ipc/generated.ts` is generated from them by
  `scripts/generate_ipc_types.py`, and CI runs `--check` so the two cannot
  drift. Generated from the models directly rather than through JSON Schema: a
  converter would turn every enum into a `$ref` chain, and a generator that
  refuses an unknown type is better than one that emits `any`.
- **Reconnect.** Partly settled (T2.56): every accepted `hello` is answered with `setup.status`, `tasks.listed`, `plugins.listed`, `memories.listed` and any outstanding `plugin.permission.requested`, and with each `reminder.fired` that nobody has received yet. For everything else, behaviour after the shell reconnects is undefined: does the core replay missed events, or does the shell re-`query` everything? A per-session sequence number would allow replay; none is specified.
- **Backpressure.** `transcript.partial` can be high-frequency. `state.changed` with a `level` comes 20 times a second (T3.33).
- **Port discovery.** The stdout line is this spec's choice. An alternative is a user-only run file; the design spec picks neither.
- **Token source.** The spec says "per-launch secret token" without saying which process mints it. This spec gives it to the shell so it never touches disk.
- **`protocol` versioning.** Minor-version compatibility rules (ignore unknown fields? reject?) are not stated.
- **Headless core.** Nothing defines what the core does when no shell ever connects — does it refuse to act, since T2+ needs an on-screen click?
- **Confirmation timeout.** `confirmation.requested` has no stated expiry; see also `03-command-pipeline.md`.
- ~~**Export path.** `data.export.ready` returns a path, but the spec does not say where the zip is written or who deletes it.~~ **Answered in T2.72:** the Downloads folder, and nobody but the user.
