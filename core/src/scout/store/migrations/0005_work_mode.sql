-- A fourth default mode: work (T2.42).
--
-- The golden set has "start work mode" and "work mode shuru karo" twice over,
-- and both went to the brain, because study, coding and focus were the only
-- modes that shipped. A work mode is as ordinary on a laptop as a study one --
-- mail and calendar up, the music stopped, the screen bright -- and the
-- wordings were already written down as things people say.
--
-- Its tool list is wider than focus's and narrower than study's: searching and
-- opening pages belong to a working hour, playing music does not.

INSERT INTO modes (id, name, trigger_phrases_json, steps_json, allowed_tools_json, created_at)
VALUES (
  '00000000-0000-4000-8000-000000000004',
  'work',
  '["work mode","start work mode","work mode chalu karo","work mode shuru karo","kaam mode","kaam shuru karo"]',
  '[{"kind":"tool","plugin":"web","tool":"open_url","arguments":{"url":"https://mail.google.com"},"label":"mail","optional":true},
    {"kind":"tool","plugin":"web","tool":"open_url","arguments":{"url":"https://calendar.google.com"},"label":"the calendar","optional":true},
    {"kind":"tool","plugin":"system","tool":"media_key","arguments":{"key":"stop"},"label":"stop the music","optional":true},
    {"kind":"tool","plugin":"system","tool":"set_brightness","arguments":{"percent":80},"label":"brightness at 80"}]',
  '["apps.open_app","web.open_url","web.web_search","system.set_brightness","system.set_volume","system.media_key"]',
  strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
);
