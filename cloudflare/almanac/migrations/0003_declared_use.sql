-- One more kind; no table, column or existing row changes. Seeded under run 1, with no run row, as 0002 explains.
-- Apply this BEFORE the code that writes the kind is merged: until then the Worker refuses it by name. Code that does not
-- know the kind reads and exports as before.
INSERT INTO kind (id, entity_types, value_type, allowed_values, unit, meaning, run_id)
VALUES ('declared_use', '["satellite"]', 'text', NULL, NULL,
        'What a named source says the satellite is used for, in that source''s own words. Not its operating status: a satellite declared operational for messaging may send no navigation message.', 1);
