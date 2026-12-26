-- A click is a route of its own (T2.43).
--
-- The task panel's tick and cross, and the mode buttons, run the same tools the
-- voice route runs -- but `commands.route` had three values and none of them
-- meant "the user clicked it". Recording a click as `rule` would make it
-- indistinguishable afterwards from somebody saying "study mode" out loud,
-- which is the distinction an audit log exists to keep.
--
-- SQLite cannot alter a CHECK constraint, and the usual rebuild -- copy the
-- rows, drop the table, rename -- must not be used here. Four tables reference
-- `commands`: `actions` (no action), `memories` (ON DELETE SET NULL),
-- `suggestions` and `feedback` (ON DELETE CASCADE). With foreign keys on, a
-- DROP performs an implicit DELETE FROM, so it would cascade away every
-- suggestion and every piece of feedback and null out the provenance of every
-- memory -- and it fails outright on `actions`, which is how this was found.
--
-- So the stored schema text is edited instead. The CHECK is enforced from the
-- parsed schema, the column list and its order do not change, and no data page
-- is touched: this is what ALTER TABLE ... DROP CONSTRAINT would do if SQLite
-- had it. `writable_schema = RESET` makes the connection re-read the schema,
-- and `integrity_check` runs afterwards in the migration's own test.

PRAGMA writable_schema = ON;

UPDATE sqlite_master
SET sql = 'CREATE TABLE commands (
  id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  transcript TEXT NOT NULL,
  route TEXT NOT NULL CHECK (route IN (''rule'',''llm'',''dictation'',''panel'')),
  intent TEXT,
  status TEXT NOT NULL CHECK (status IN (''ok'',''failed'',''cancelled'',''refused'')),
  stt_ms INTEGER, total_ms INTEGER,
  created_at TEXT NOT NULL
)'
WHERE type = 'table' AND name = 'commands';

PRAGMA writable_schema = RESET;
