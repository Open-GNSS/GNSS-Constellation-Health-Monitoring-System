-- Two more kinds; no table, column or existing row changes. Apply this BEFORE the code that writes them is merged, as 0003.
-- Text, not number: the Worker refuses "unknown" for a number kind, and a figure taken out of the registry becomes unknown.
INSERT INTO kind (id, entity_types, value_type, allowed_values, unit, meaning, run_id)
VALUES ('launch_date', '["satellite"]', 'text', NULL, NULL,
        'The UTC day it was launched, YYYY-MM-DD.', 1);
INSERT INTO kind (id, entity_types, value_type, allowed_values, unit, meaning, run_id)
VALUES ('design_life', '["satellite"]', 'text', NULL, 'years',
        'The design life a named source publishes for the satellite, or for its design generation.', 1);
