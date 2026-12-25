-- One more kind; no table, column or existing row changes. Apply this BEFORE the code that writes it is merged, as 0004.
-- Text, not number: the Worker refuses "unknown" for a number kind, and a row taken out of the registry becomes unknown.
INSERT INTO kind (id, entity_types, value_type, allowed_values, unit, meaning, run_id)
VALUES ('held_longitude', '["satellite"]', 'text', NULL, 'degrees east',
        'The longitude its operator holds it at, or the centre of its ground track; west is negative.', 1);
