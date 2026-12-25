-- Per-file checksums for an installed plugin (T2.4).
--
-- `F10-plugin-system.md` §4.4 sends a plugin back to pending when its folder
-- changes after approval, "with the change named". One folder-wide SHA-256 can
-- say that something changed; it cannot say what, and "something in this
-- folder changed" is not a sentence a user can act on. This column holds the
-- digest of each file, so the message can name the file that was edited or
-- added -- which is also what tells a plugin that updated itself apart from
-- one whose author shipped a new version.
--
-- Added as a column rather than a table: it is one JSON object per plugin,
-- read and written with the row it belongs to and meaningless without it.

ALTER TABLE plugins ADD COLUMN files_json TEXT NOT NULL DEFAULT '{}';
