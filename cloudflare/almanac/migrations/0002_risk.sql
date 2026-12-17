-- Risk v1 adds one kind; existing rows and kinds remain untouched.
-- No run row of its own: the kind is seeded under run 1 (the migration run), so a restore that replays every migration
-- on an empty database seeds exactly what the live database holds (a run row here would take id 2 on restore, which
-- live is the first engine run, and the nightly export's seed check would fail).
INSERT INTO kind (id, entity_types, value_type, allowed_values, unit, meaning, run_id)
VALUES ('risk', '["satellite","plane","constellation"]', 'text',
        '["low","moderate","high","out of service","no data"]', NULL,
        'Operational risk from every applicable risk v1 rule; the most severe finding wins.', 1);
