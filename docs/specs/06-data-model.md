# 06 — Data model

Derived from `docs/design/scout-design-spec.md` (Local-only data design).

All user data lives in **one encrypted SQLite file inside the Windows user's own
profile**. One Windows account means one Scout profile; a second account on the
same PC gets completely separate data. **Nothing is synced in v1.**

## 1. Where things are stored

| Location | Contents | Protection |
| --- | --- | --- |
| `%LOCALAPPDATA%\Scout\data\scout.db` | All user data (schema below) | SQLCipher AES-256; user-only folder permissions |
| Windows Credential Manager | Database key, AI provider API keys | Protected by Windows for the logged-in user |
| `%APPDATA%\Scout\config.toml` | Non-secret settings (hotkeys, language, theme) | User-only permissions |
| `%LOCALAPPDATA%\Scout\models\` | Speech, voice and wake-word models | Checked against SHA-256 on download |
| `%LOCALAPPDATA%\Scout\plugins\` | User-installed plugins | Checksum recorded at install |
| `%LOCALAPPDATA%\Scout\logs\` | App logs, rotated daily | Sensitive values masked; kept 14 days |
| `%LOCALAPPDATA%\Scout\cache\` | Temporary screenshots | Deleted after each request and on start |
| `%LOCALAPPDATA%\Scout\browser\` | The profile of Scout's own browser window (F20, not built yet): cookies and signed-in sessions | User-only folder permissions; removed by "sign out of all sites" and "delete everything" |

No secret is ever written to `config.toml` or to the database. The database holds
`providers.secret_ref` — the **name** of a Credential Manager entry, never a key.

## 2. Retention defaults

The user can change these in settings.

| Data | Kept for |
| --- | --- |
| Raw audio | Never stored |
| Screenshots | Deleted immediately after use |
| Conversations and commands | 90 days (7 days to forever) |
| Action audit log | 180 days |
| Memories and tasks | Until the user deletes them |
| Daily metrics | 1 year |
| App logs | 14 days |
| Copies of the database from before an upgrade | 14 days, or as long as conversations if that is less |

Retention clean-up is the Store module's job: `scout.store.retention` runs it once
at start-up and once a day after that (T2.1). The windows above are the defaults;
the user's own values live in `settings` under the keys in the open questions
below.

## 3. User controls

- View, edit and delete memories.
- "Forget the last hour".
- Export everything as a JSON zip.
- Delete everything: every row, the database file and its copies, the logs, the
  screenshot cache and the key the database was encrypted with, and the provider
  keys if the user says so. The speech models, the plugins the user added (which
  are no longer approved) and `config.toml` stay (T2.72).

"Forget the last hour" removes the messages, the memories and the commands of
that hour. A command that did something keeps its row, without what was said,
because the audit log is append-only and points at it.

Exposed over IPC as `mutate`, `data.export` and `data.erase`
(`05-ipc-protocol.md` §9).

## 4. Conventions

- IDs are UUID text.
- Times are ISO 8601 UTC.
- Booleans are `INTEGER` 0/1.
- JSON-valued columns end in `_json` and are validated with a Pydantic model on
  the way in and out — SQLite does not check them.

## 5. Schema

```sql
CREATE TABLE profile (
  id INTEGER PRIMARY KEY CHECK (id = 1),          -- exactly one row
  display_name TEXT NOT NULL,
  language TEXT NOT NULL DEFAULT 'en-IN',         -- en-IN, hi-IN, hinglish
  timezone TEXT NOT NULL DEFAULT 'Asia/Kolkata',
  schema_version INTEGER NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE settings (
  key TEXT PRIMARY KEY,
  value_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE providers (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('gemini','groq','openai_compat','anthropic','ollama')),
  model TEXT NOT NULL,
  base_url TEXT,
  secret_ref TEXT,                                -- name of the Credential Manager entry, never the key
  is_default INTEGER NOT NULL DEFAULT 0,
  daily_token_budget INTEGER
);

CREATE TABLE modes (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  trigger_phrases_json TEXT NOT NULL,             -- ["study mode", "padhai mode"]
  steps_json TEXT NOT NULL,                       -- ordered tool calls
  allowed_tools_json TEXT,                        -- null = default set
  created_at TEXT NOT NULL
);

CREATE TABLE sessions (
  id TEXT PRIMARY KEY,
  mode_id TEXT REFERENCES modes(id),
  channel TEXT NOT NULL CHECK (channel IN ('voice','text')),
  started_at TEXT NOT NULL,
  ended_at TEXT
);

CREATE TABLE messages (
  id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  role TEXT NOT NULL CHECK (role IN ('user','assistant','tool','system')),
  content TEXT NOT NULL,
  is_untrusted INTEGER NOT NULL DEFAULT 0,        -- came from screen, web, file or clipboard
  tokens_in INTEGER, tokens_out INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE commands (
  id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  transcript TEXT NOT NULL,
  route TEXT NOT NULL CHECK (route IN ('rule','llm','dictation','panel')),
  intent TEXT,
  status TEXT NOT NULL CHECK (status IN ('ok','failed','cancelled','refused')),
  stt_ms INTEGER, total_ms INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE actions (                            -- append-only audit log
  id TEXT PRIMARY KEY,
  command_id TEXT NOT NULL REFERENCES commands(id),
  seq INTEGER NOT NULL,
  plugin_id TEXT NOT NULL,
  tool TEXT NOT NULL,
  args_json TEXT NOT NULL,                        -- sensitive fields masked
  risk_tier INTEGER NOT NULL CHECK (risk_tier BETWEEN 0 AND 4),
  confirmation TEXT NOT NULL CHECK (confirmation IN ('none','voice','click','typed','denied')),
  status TEXT NOT NULL CHECK (status IN ('ok','failed','refused','undone')),
  error TEXT,
  undo_json TEXT,
  undoes TEXT,                                    -- the action this row took back
  prev_hash TEXT, row_hash TEXT NOT NULL,         -- tamper-evident chain
  created_at TEXT NOT NULL
);

CREATE TABLE plugins (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  version TEXT NOT NULL,
  source TEXT NOT NULL CHECK (source IN ('builtin','local','registry')),
  manifest_json TEXT NOT NULL,
  granted_permissions_json TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 1,
  sha256 TEXT NOT NULL,
  installed_at TEXT NOT NULL
);

CREATE TABLE memories (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('fact','preference','note','episode')),
  content TEXT NOT NULL,
  source_command_id TEXT REFERENCES commands(id) ON DELETE SET NULL,
  importance INTEGER NOT NULL DEFAULT 3 CHECK (importance BETWEEN 1 AND 5),
  pinned INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  last_used_at TEXT,
  expires_at TEXT
);

CREATE VIRTUAL TABLE memory_vectors USING vec0(   -- sqlite-vec extension
  memory_id TEXT PRIMARY KEY,
  embedding FLOAT[384]
);

CREATE TABLE tasks (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  notes TEXT,
  due_at TEXT, remind_at TEXT,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','done','cancelled')),
  created_at TEXT NOT NULL,
  completed_at TEXT
);

CREATE TABLE suggestions (
  id TEXT PRIMARY KEY,
  command_id TEXT REFERENCES commands(id) ON DELETE CASCADE,
  text TEXT NOT NULL,
  accepted INTEGER,                               -- null = ignored
  created_at TEXT NOT NULL
);

CREATE TABLE feedback (
  id TEXT PRIMARY KEY,
  command_id TEXT NOT NULL REFERENCES commands(id) ON DELETE CASCADE,
  rating INTEGER NOT NULL CHECK (rating IN (-1, 1)),
  note TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE metrics_daily (
  day TEXT PRIMARY KEY,
  commands INTEGER NOT NULL, ok INTEGER NOT NULL,
  avg_total_ms INTEGER, tokens INTEGER
);

CREATE INDEX idx_commands_created ON commands(created_at);
CREATE INDEX idx_actions_command ON actions(command_id, seq);
CREATE INDEX idx_tasks_remind ON tasks(status, remind_at);
CREATE INDEX idx_memories_kind ON memories(kind, last_used_at);
```

## 6. Table notes

| Table | Purpose and rules |
| --- | --- |
| `profile` | Exactly one row, enforced by `CHECK (id = 1)`. Holds `schema_version`. |
| `settings` | Key/value, including `wake_word`, retention windows, personality settings. |
| `providers` | One row per configured LLM provider. `secret_ref` only — never a key. `daily_token_budget` caps spend (LLM10). |
| `modes` | Workspace modes (F11). `allowed_tools_json` narrows the tool set the brain may use. |
| `sessions` | A conversation. `channel` is `voice` or `text`. |
| `messages` | Turn history. **`is_untrusted` drives the Guard's untrusted-content rule.** |
| `commands` | One row per request, with route, status and timings — the source for the latency metrics. `panel` is a click in one of Scout's own screens (T2.43): it runs the same tool through the same Guard, and stays distinguishable from the same thing said out loud. |
| `actions` | **Append-only audit log.** One row per tool call. `args_json` has sensitive fields masked. `prev_hash`/`row_hash` form a tamper-evident chain through every row in the order it was written; where it ends and where it was cut are kept in Credential Manager (ADR 0012). Rows are never updated: `row_hash` covers `status`, so an in-place change to `undone` would break the chain at that row. An undo is recorded by appending the undoing call, whose `undoes` names the row it took back (ADR 0013), and `ActionRepository` refuses every update and delete in code (T2.1). |
| `plugins` | Installed plugins with the manifest, the granted subset of permissions, and the SHA-256 recorded at install. |
| `memories` | Saved only on "remember" or user approval. `pinned` survives retention. `expires_at` supports temporary notes. |
| `memory_vectors` | 384-dimension embeddings via sqlite-vec, matching the fastembed model. Keyed to `memories.id`. |
| `tasks` | Voice-created tasks; `idx_tasks_remind` serves the scheduler. |
| `suggestions` | At most one per command. `accepted` null means ignored — silence counts as no. |
| `feedback` | Thumbs up or down per command, used in the weekly review. |
| `metrics_daily` | Local counters only. Nothing is uploaded; the user may export. |

## 7. Migrations

- Numbered SQL files in the repo (`core/scout/store/migrations/`).
- The core **backs up the database before applying any migration**.
- The applied version is recorded in `profile.schema_version`.
- A `voice_profiles` table is added later, with voice verification (F24).

## 8. Encryption and keys

- The file is encrypted with **SQLCipher (AES-256)**.
- The database key and provider API keys live in **Windows Credential Manager**,
  reachable through `keyring`.
- The Scout data folder is readable by the user only.

## Open questions

- No stated default for `settings` keys — which keys exist at first run, and with what values? **Partly answered in T2.1:** the retention windows are `retention.conversations_days`, `retention.actions_days`, `retention.metrics_days` and `retention.logs_days`, each falling back to the default in §2 when unset or unreadable. The rest are still unstated.
- ~~`actions.row_hash`: the hashing input (which columns, which order, which encoding) and the algorithm are not specified. Neither is how the chain starts (`prev_hash` of the first row).~~ **Answered in T1.29 by ADR 0009:** SHA-256 over a canonical JSON object of every column the row asserts, `prev_hash` included and `undo_json` excluded, keys sorted, no spaces, UTF-8. The first row's `prev_hash` is the empty string.
- ~~Retention windows are per data type, but `messages` has no row; it presumably follows "conversations and commands" at 90 days — not stated.~~ **Answered in T2.1:** messages follow conversations, at 90 days. A turn is half a conversation; keeping one side longer than the other would leave transcripts with the replies deleted.
- ~~`metrics_daily` keeps 1 year, but there is no stated rule for what happens to `commands` rows after 90 days when the metrics derived from them are still live.~~ **Answered in T2.1:** `metrics_daily` holds counters that were already aggregated, so removing the commands behind them changes nothing; the metrics keep their own year. Separately, a command that still has audit rows is kept until those age out at 180 days, because `actions.command_id` is a foreign key with no cascade — the audit log outliving the transcript is the point of keeping it twice as long.
- ~~`memory_vectors` is a virtual table with no `ON DELETE` link to `memories`; deleting a memory must delete its vector in application code — undocumented.~~ **Answered in T2.1:** `MemoryRepository` has no delete of its own; both rows go through `Store.forget_memory`, which removes the vector first. A vector left behind would keep a deleted memory findable.
- No specified behaviour for a database that fails to open (wrong key, corrupt file): refuse to start, or start with memory disabled?
- Migration rollback is not covered — only backup before applying.
- ~~The JSON zip export format (file names, structure, whether masked fields are included) is not defined anywhere.~~ **Answered in T2.1:** `scout-export-<stamp>.zip` holds `manifest.json` and one `tables/<name>.json` per table, each a JSON array of row objects, every value exactly as stored. Masked arguments stay masked, because the real values were never written down; `providers.secret_ref` is the name of a credential, and no key is in the file.
- `plugins.sha256` is recorded at install; nothing says whether it is re-verified at load. **Answered in F10 §4.4:** it is checked on every start, and a folder whose checksum changed goes back to pending.
