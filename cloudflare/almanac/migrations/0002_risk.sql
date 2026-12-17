-- Risk v1 adds a kind; existing rows and kinds remain untouched.
INSERT INTO run (engine, job, code_version, started_at, finished_at, result, idempotency_key,
                 request_sha256, rows_written, recorded_at)
VALUES ('migration', 'migration 0002', '0002', '2026-12-17T00:00:00Z', '2026-12-17T00:00:00Z', 'ok',
        'migration:0002', '0000000000000000000000000000000000000000000000000000000000000000', 1, '2026-12-17T00:00:00Z');
INSERT INTO kind (id, entity_types, value_type, allowed_values, unit, meaning, run_id)
VALUES ('risk', '["satellite","plane","constellation"]', 'text',
        '["low","moderate","high","out of service","no data"]', NULL,
        'Operational risk from every applicable risk v1 rule; the most severe finding wins.',
        (SELECT id FROM run WHERE idempotency_key = 'migration:0002'));
