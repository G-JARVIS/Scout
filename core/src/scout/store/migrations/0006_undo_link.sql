-- Which action an undo took back (T3.3, ADR 0013).
--
-- An undo is a new row in `actions` and never an edit to the old one, because
-- `row_hash` covers the whole row. This column is what ties the two together:
-- it names the action the row took back, and is null on every other row.
--
-- It is part of the digest only when it is set, so every row already written
-- keeps the digest it has. No foreign key: the row it names may age out first.

ALTER TABLE actions ADD COLUMN undoes TEXT;

-- "Has this been undone?" is asked once for each row of the action log.
CREATE INDEX idx_actions_undoes ON actions(undoes) WHERE undoes IS NOT NULL;
