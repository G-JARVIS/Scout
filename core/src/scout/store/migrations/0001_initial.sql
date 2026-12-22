-- Migration 0001: the schema from docs/specs/06-data-model.md section 3.
--
-- Copied from the spec rather than rewritten, so a reader can diff the two.
-- The only additions are the schema_version row, which the migration runner
-- needs, and PRAGMA user_version, which lets a tool read the version without
-- the key.
--
-- Every timestamp is UTC text. actions is append-only and hash-chained:
-- row_hash covers prev_hash, so editing one row invalidates every row after it.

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
  route TEXT NOT NULL CHECK (route IN ('rule','llm','dictation')),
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

-- The single profile row exists from the start because it carries
-- schema_version, which the runner reads on every open. display_name is left
-- empty for first-run setup to fill; CHECK (id = 1) is what keeps the row
-- single.
INSERT INTO profile (id, display_name, schema_version, created_at)
VALUES (1, '', 1, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
ON CONFLICT (id) DO UPDATE SET schema_version = 1;

PRAGMA user_version = 1;
