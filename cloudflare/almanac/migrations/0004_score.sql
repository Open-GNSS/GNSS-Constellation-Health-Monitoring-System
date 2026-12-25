-- One more kind; no table, column or existing row changes. Seeded under run 1, with no run row, as 0002 explains.
-- Apply this BEFORE the job that writes the kind is merged: until then the Worker refuses it by name. Code that does
-- not know the kind reads and exports as before.
INSERT INTO kind (id, entity_types, value_type, allowed_values, unit, meaning, run_id)
VALUES ('score', '["satellite","constellation"]', 'text', NULL, NULL,
        'The score out of 100 the dashboard shows, or "no data". Its evidence holds the health, dependability, counts and parts behind it, and what each was worked out from.', 1);
