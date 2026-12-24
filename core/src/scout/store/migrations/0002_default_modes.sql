-- Migration 0002: the three workspace modes Scout ships with (T2.3, F11).
--
-- Rows rather than code, for two reasons. They are the user's to edit or
-- delete from the first run, and a default that lives in code comes back every
-- time Scout starts, which makes "delete this mode" a lie. And the design
-- spec's own example of a mode is a row -- "Opens notes, the college portal
-- and focus music, starts a 50-minute timer" -- so the shipped ones are
-- written the same way a user's would be.
--
-- Every step names a tool that the plugins in this repository already declare,
-- at T0 or T1, and every step is inside the mode's own allowed_tools_json.
-- `scout.modes.validate` refuses a mode that breaks either rule, so a mistake
-- here is a failing test rather than a mode that stops halfway through.
--
-- The user-specific parts of the design spec's example are deliberately absent.
-- Nobody's college portal URL or music taste can be guessed, and a default
-- that opens the wrong site is worse than one that opens nothing: the steps
-- here are the ones that are right on any laptop, and the rest is what the
-- user adds.

INSERT INTO modes (id, name, trigger_phrases_json, steps_json, allowed_tools_json, created_at)
VALUES (
  '00000000-0000-4000-8000-000000000001',
  'study',
  '["study mode","padhai mode","study mode chalu karo","padhai shuru karo"]',
  '[{"kind":"tool","plugin":"apps","tool":"open_app","arguments":{"name":"notepad"},"label":"notes","optional":true},
    {"kind":"tool","plugin":"web","tool":"youtube_search","arguments":{"query":"lofi study beats"},"label":"focus music","optional":true},
    {"kind":"tool","plugin":"system","tool":"set_volume","arguments":{"percent":30},"label":"volume at 30"},
    {"kind":"timer","minutes":50,"label":"study timer"}]',
  '["apps.open_app","web.open_url","web.web_search","web.youtube_search","system.set_volume","system.set_brightness","system.media_key"]',
  strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
);

INSERT INTO modes (id, name, trigger_phrases_json, steps_json, allowed_tools_json, created_at)
VALUES (
  '00000000-0000-4000-8000-000000000002',
  'coding',
  '["coding mode","code mode","coding mode chalu karo"]',
  '[{"kind":"tool","plugin":"apps","tool":"open_app","arguments":{"name":"code"},"label":"the editor","optional":true},
    {"kind":"tool","plugin":"web","tool":"open_url","arguments":{"url":"https://github.com"},"label":"github","optional":true},
    {"kind":"tool","plugin":"system","tool":"media_key","arguments":{"key":"stop"},"label":"stop the music","optional":true},
    {"kind":"tool","plugin":"system","tool":"set_brightness","arguments":{"percent":80},"label":"brightness at 80"}]',
  '["apps.open_app","web.open_url","web.web_search","system.set_brightness","system.set_volume","system.media_key"]',
  strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
);

-- Focus mode's list is deliberately short. It is the one that shows what the
-- ceiling is for: while it is on, the brain may change the volume and the
-- music and nothing else -- it cannot open an app or a page, whatever it is
-- asked for, until the mode is stopped.
INSERT INTO modes (id, name, trigger_phrases_json, steps_json, allowed_tools_json, created_at)
VALUES (
  '00000000-0000-4000-8000-000000000003',
  'focus',
  '["focus mode","focus mode chalu karo","dhyan mode"]',
  '[{"kind":"tool","plugin":"system","tool":"media_key","arguments":{"key":"stop"},"label":"stop the music"},
    {"kind":"tool","plugin":"system","tool":"set_volume","arguments":{"percent":0},"label":"volume off"},
    {"kind":"timer","minutes":25,"label":"focus timer"}]',
  '["system.set_volume","system.media_key"]',
  strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
);

PRAGMA user_version = 2;
