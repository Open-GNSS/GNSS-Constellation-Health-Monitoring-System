-- The Almanac, migration 0001: the core schema (design of 16 Dec 2026, slice v1).
--
-- Four layers in one database: identity (constellation, plane, slot, block, launch, satellite, satellite_identifier,
-- slot_period, source), the kinds of fact, assertions (what a source said or we measured) and decisions (what we hold
-- to be true, with every input it used, beat or was confirmed by). Every row names the run that wrote it.
--
-- NOTHING IS EVER EDITED. Create = a new row; update = a newer row; delete = a retraction row. Every table refuses
-- UPDATE and DELETE (the triggers at the end), so history cannot be rewritten, even by mistake. Later migrations ADD
-- tables and columns; they never change these.
--
-- Times are UTC text, exactly 'YYYY-MM-DDTHH:MM:SSZ'. Every time column has the same CHECK,
-- `x IS strftime(..., x, '+0 seconds')` (the modifier makes SQLite normalise, so hour 24 reads as the next day):
-- a value SQLite cannot read gives NULL there, and `IS` (unlike `=`) is false for NULL against text, so it is refused,
-- as are other offsets, a missing Z, fractions and impossible dates (30 Feb reads as 2 Mar, which differs). A NULL
-- time is allowed only where the column is nullable; every required time is NOT NULL. Intervals are half-open.

-- ------------------------------------------------------------------ Runs
-- One engine run, written once, in the same batch as its rows, so it never needs finishing later. A failed run is a
-- run row with no children. Row 1 is this migration itself, so seeded rows name a run too.
CREATE TABLE run (
    id               INTEGER PRIMARY KEY,
    engine           TEXT NOT NULL,                          -- from the token, never from the caller
    job              TEXT NOT NULL,
    code_version     TEXT NOT NULL,                          -- git sha of the code that ran
    started_at       TEXT NOT NULL CHECK (started_at IS strftime('%Y-%m-%dT%H:%M:%SZ', started_at, '+0 seconds')),
    finished_at      TEXT NOT NULL CHECK (finished_at IS strftime('%Y-%m-%dT%H:%M:%SZ', finished_at, '+0 seconds')),
    result           TEXT NOT NULL CHECK (result IN ('ok', 'failed')),
    idempotency_key  TEXT NOT NULL UNIQUE,
    request_sha256   TEXT NOT NULL CHECK (length(request_sha256) = 64 AND request_sha256 NOT GLOB '*[^0-9a-f]*'),
    rows_written     INTEGER NOT NULL CHECK (rows_written >= 0),
    recorded_at      TEXT NOT NULL CHECK (recorded_at IS strftime('%Y-%m-%dT%H:%M:%SZ', recorded_at, '+0 seconds')),
    CHECK (finished_at >= started_at)
);
INSERT INTO run VALUES (1, 'migration', 'migration 0001', '0001', '2026-12-17T00:00:00Z', '2026-12-17T00:00:00Z', 'ok',
    'migration:0001', '0000000000000000000000000000000000000000000000000000000000000000', 0, '2026-12-17T00:00:00Z');

-- -------------------------------------------------------------- Identity
-- Anything a fact can be about. Assertions and decisions point here with a real foreign key, so a typo or a stale ID
-- is refused. Each typed table below points back with (id, type), so a satellite's entity row must say 'satellite'.
-- IDs: constellation = its SVN letter ('G'); plane = letter/plane ('C/3'); slot = letter/plane/slot ('C/3/C-1');
-- satellite = its SVN ('G063', or a sighting's stand-in 'I-101228'); source = a lowercase name ('broadcast-health').
CREATE TABLE entity (
    id      TEXT NOT NULL PRIMARY KEY CHECK (length(id) BETWEEN 1 AND 64),
    type    TEXT NOT NULL CHECK (type IN ('constellation', 'plane', 'slot', 'satellite', 'source')),
    run_id  INTEGER NOT NULL REFERENCES run (id),
    UNIQUE (id, type)
);

CREATE TABLE constellation (
    id           TEXT NOT NULL PRIMARY KEY CHECK (id IN ('C', 'E', 'G', 'I', 'J', 'R')),
    entity_type  TEXT NOT NULL DEFAULT 'constellation' CHECK (entity_type = 'constellation'),
    name         TEXT NOT NULL UNIQUE,
    run_id       INTEGER NOT NULL REFERENCES run (id),
    FOREIGN KEY (id, entity_type) REFERENCES entity (id, type)
);

CREATE TABLE plane (
    id               TEXT NOT NULL PRIMARY KEY,
    entity_type      TEXT NOT NULL DEFAULT 'plane' CHECK (entity_type = 'plane'),
    constellation    TEXT NOT NULL REFERENCES constellation (id),
    name             TEXT NOT NULL,                          -- as the registry names it ('3', 'I', 'G')
    orbit_class      TEXT CHECK (orbit_class IN ('MEO', 'IGSO', 'GEO')),
    inclination_deg  REAL CHECK (inclination_deg IS NULL OR typeof(inclination_deg) IN ('real', 'integer')),   -- nominal; NULL until given
    node_deg         REAL CHECK (node_deg IS NULL OR typeof(node_deg) IN ('real', 'integer')),
    run_id           INTEGER NOT NULL REFERENCES run (id),
    CHECK (id = constellation || '/' || name),
    FOREIGN KEY (id, entity_type) REFERENCES entity (id, type)
);

CREATE TABLE slot (
    id             TEXT NOT NULL PRIMARY KEY,
    entity_type    TEXT NOT NULL DEFAULT 'slot' CHECK (entity_type = 'slot'),
    plane          TEXT NOT NULL REFERENCES plane (id),
    name           TEXT NOT NULL,                            -- as the registry names it ('C-1', '094E')
    longitude_deg  REAL CHECK (longitude_deg IS NULL OR typeof(longitude_deg) IN ('real', 'integer')),   -- nominal, geostationary
    run_id         INTEGER NOT NULL REFERENCES run (id),
    CHECK (id = plane || '/' || name),
    FOREIGN KEY (id, entity_type) REFERENCES entity (id, type)
);

-- A design generation. Richer columns (bus, design life) arrive in v2 by adding, never migrating.
CREATE TABLE block (
    id             TEXT NOT NULL PRIMARY KEY,                         -- the registry's block name ('GPS-IIF')
    constellation  TEXT NOT NULL REFERENCES constellation (id),
    run_id         INTEGER NOT NULL REFERENCES run (id)
);

-- One launch: which satellites flew together. The id is the COSPAR launch designator ('2007-011').
CREATE TABLE launch (
    id           TEXT NOT NULL PRIMARY KEY CHECK (id GLOB '[12][0-9][0-9][0-9]-[0-9][0-9][0-9]'),
    launched_on  TEXT CHECK (launched_on IS strftime('%Y-%m-%dT%H:%M:%SZ', launched_on, '+0 seconds')),
    run_id       INTEGER NOT NULL REFERENCES run (id)
);

-- One physical spacecraft. The SVN starts with its constellation's letter, so it never collides across constellations.
CREATE TABLE satellite (
    svn            TEXT NOT NULL PRIMARY KEY CHECK (svn GLOB '[CEGIJR][0-9][0-9][0-9]'
                   OR (svn GLOB '[CEGIJR]-[1-9]*' AND substr(svn, 3) NOT GLOB '*[^0-9]*')),   -- GLOB's * is any text
    entity_type    TEXT NOT NULL DEFAULT 'satellite' CHECK (entity_type = 'satellite'),
    constellation  TEXT NOT NULL REFERENCES constellation (id) CHECK (constellation = substr(svn, 1, 1)),
    block          TEXT NOT NULL REFERENCES block (id),
    launch         TEXT REFERENCES launch (id),
    name           TEXT,                                     -- the dashboard's name for it, when it has one
    run_id         INTEGER NOT NULL REFERENCES run (id),
    FOREIGN KEY (svn, entity_type) REFERENCES entity (id, type)
);

-- One identifier held for a period. No valid_to: a period ends where the next one for the same satellite and scheme
-- starts, so closing one never needs an UPDATE. value NULL = none held from valid_from. valid_from NULL = held from the
-- start (NORAD and COSPAR never change). No two satellites may hold the same PRN at the same time: the API checks that.
CREATE TABLE satellite_identifier (
    id          INTEGER PRIMARY KEY,
    svn         TEXT NOT NULL REFERENCES satellite (svn),
    scheme      TEXT NOT NULL CHECK (scheme IN ('PRN', 'NORAD', 'COSPAR')),
    value       TEXT CHECK (value IS NULL OR (typeof(value) = 'text' AND length(value) > 0)),
    valid_from  TEXT CHECK (valid_from IS strftime('%Y-%m-%dT%H:%M:%SZ', valid_from, '+0 seconds')),
    run_id      INTEGER NOT NULL REFERENCES run (id),
    CHECK (valid_from IS NOT NULL OR scheme IN ('NORAD', 'COSPAR'))
);
CREATE UNIQUE INDEX satellite_identifier_period ON satellite_identifier (svn, scheme, ifnull(valid_from, ''));
CREATE INDEX satellite_identifier_value ON satellite_identifier (scheme, value);

-- A satellite in a slot from valid_from (end derived the same way). The slot must be in the satellite's constellation.
CREATE TABLE slot_period (
    id          INTEGER PRIMARY KEY,
    svn         TEXT NOT NULL REFERENCES satellite (svn),
    slot        TEXT REFERENCES slot (id),                   -- NULL = in no known slot from valid_from
    valid_from  TEXT NOT NULL CHECK (valid_from IS strftime('%Y-%m-%dT%H:%M:%SZ', valid_from, '+0 seconds')),
    run_id      INTEGER NOT NULL REFERENCES run (id),
    UNIQUE (svn, valid_from),
    CHECK (slot IS NULL OR substr(slot, 1, 1) = substr(svn, 1, 1))
);

-- Who publishes. origin says which sources are not independent of each other (the broadcast flag and an operator's
-- notices share the operator). A grade can change, so a grade is an assertion about the source, never a column.
CREATE TABLE source (
    id           TEXT NOT NULL PRIMARY KEY CHECK (id NOT GLOB '*[^a-z0-9-]*'),
    entity_type  TEXT NOT NULL DEFAULT 'source' CHECK (entity_type = 'source'),
    name         TEXT NOT NULL,
    origin       TEXT NOT NULL,                              -- 'operator:galileo', 'igs', 'gcat', 'opengnss', 'person'
    run_id       INTEGER NOT NULL REFERENCES run (id),
    FOREIGN KEY (id, entity_type) REFERENCES entity (id, type)
);

-- ------------------------------------------------------------- Kinds
-- What can be asserted. A new thing to track is a new row here, never a new column or table. The API refuses any
-- assertion or decision that breaks its kind: entity type, value type, allowed values.
CREATE TABLE kind (
    id              TEXT NOT NULL PRIMARY KEY CHECK (id NOT GLOB '*[^a-z0-9_]*'),
    entity_types    TEXT NOT NULL CHECK (json_valid(entity_types) AND json_type(entity_types) = 'array'),
    value_type      TEXT NOT NULL CHECK (value_type IN ('text', 'number')),
    allowed_values  TEXT CHECK (allowed_values IS NULL OR (json_valid(allowed_values) AND json_type(allowed_values) = 'array')),
    unit            TEXT,
    meaning         TEXT NOT NULL,
    run_id          INTEGER NOT NULL REFERENCES run (id)
);
INSERT INTO kind VALUES
    ('operating_status', '["satellite"]', 'text',
     '["in service","not usable","testing","spare","retired","unknown"]', NULL,
     'Whether the satellite''s signal may be used today, as its sources say.', 1),
    ('lifecycle_phase', '["satellite"]', 'text',
     '["built","launched","orbit raising","drifting to slot","commissioning","operational","spare","retired","disposed","failed","unknown"]',
     NULL, 'Where the satellite is in its life, kept apart from operating_status.', 1);

-- --------------------------------------------------------- Assertions
-- One typed, dated claim about one entity, always pointing at its evidence. run_id, written_by and recorded_at are
-- set by the API from the token, never by the caller. ref is the caller's own name for the row within its run, so a
-- replayed request gets back the same ids.
CREATE TABLE assertion (
    id               INTEGER PRIMARY KEY,
    run_id           INTEGER NOT NULL REFERENCES run (id),
    ref              TEXT NOT NULL,
    entity_id        TEXT NOT NULL REFERENCES entity (id),
    kind             TEXT NOT NULL REFERENCES kind (id),
    value            TEXT NOT NULL CHECK (typeof(value) = 'text'),
    valid_from       TEXT NOT NULL CHECK (valid_from IS strftime('%Y-%m-%dT%H:%M:%SZ', valid_from, '+0 seconds')),
    valid_to         TEXT CHECK (valid_to IS strftime('%Y-%m-%dT%H:%M:%SZ', valid_to, '+0 seconds') AND (valid_to IS NULL OR valid_to > valid_from)),
    observed_at      TEXT NOT NULL CHECK (observed_at IS strftime('%Y-%m-%dT%H:%M:%SZ', observed_at, '+0 seconds')),
    basis            TEXT NOT NULL CHECK (basis IN ('reported', 'measured', 'projected', 'person')),
    method           TEXT,                                   -- how a projection was made; required for one
    source_id        TEXT NOT NULL REFERENCES source (id),
    evidence         TEXT NOT NULL CHECK (length(evidence) > 0),   -- where: file, branch or document, and the line
    evidence_sha256  TEXT CHECK (evidence_sha256 IS NULL OR (length(evidence_sha256) = 64 AND evidence_sha256 NOT GLOB '*[^0-9a-f]*')),
    written_by       TEXT NOT NULL,
    recorded_at      TEXT NOT NULL CHECK (recorded_at IS strftime('%Y-%m-%dT%H:%M:%SZ', recorded_at, '+0 seconds')),
    UNIQUE (run_id, ref),
    CHECK (basis <> 'projected' OR method IS NOT NULL)
);
CREATE INDEX assertion_key ON assertion (entity_id, kind, observed_at);

-- One per assertion. It withdraws the assertion; a retracted input still shows in the trace, struck through.
CREATE TABLE retraction (
    id            INTEGER PRIMARY KEY,
    assertion_id  INTEGER NOT NULL UNIQUE REFERENCES assertion (id),
    reason        TEXT NOT NULL CHECK (length(reason) > 0),
    by            TEXT NOT NULL CHECK (length(by) > 0),      -- a person ('github:login') or an engine
    pr_url        TEXT,
    run_id        INTEGER NOT NULL REFERENCES run (id),
    recorded_at   TEXT NOT NULL CHECK (recorded_at IS strftime('%Y-%m-%dT%H:%M:%SZ', recorded_at, '+0 seconds'))
);

-- ---------------------------------------------------------- Decisions
-- The value we hold for an entity and kind from valid_from (when it became true in the world), known at decided_at
-- (when we knew it). Each one names the decision it supersedes, which must be the current one, so a slow older run
-- can never overwrite a newer decision. The current decision is the one nothing supersedes: the two indexes make
-- that exactly one per entity and kind.
CREATE TABLE decision (
    id            INTEGER PRIMARY KEY,
    run_id        INTEGER NOT NULL REFERENCES run (id),
    ref           TEXT NOT NULL,
    entity_id     TEXT NOT NULL REFERENCES entity (id),
    kind          TEXT NOT NULL REFERENCES kind (id),
    value         TEXT NOT NULL CHECK (typeof(value) = 'text'),
    valid_from    TEXT NOT NULL CHECK (valid_from IS strftime('%Y-%m-%dT%H:%M:%SZ', valid_from, '+0 seconds')),
    decided_at    TEXT NOT NULL CHECK (decided_at IS strftime('%Y-%m-%dT%H:%M:%SZ', decided_at, '+0 seconds')),
    rule          TEXT NOT NULL,
    rule_version  TEXT NOT NULL,
    supersedes    INTEGER UNIQUE REFERENCES decision (id),
    written_by    TEXT NOT NULL,
    UNIQUE (run_id, ref)
);
CREATE UNIQUE INDEX decision_first ON decision (entity_id, kind) WHERE supersedes IS NULL;
CREATE INDEX decision_key ON decision (entity_id, kind, decided_at);

-- Every assertion a decision considered, and its part: won (exactly one, unless the value is 'unknown', which no
-- source decided), beat, confirms or contradicts (from a different origin).
CREATE TABLE decision_input (
    decision_id   INTEGER NOT NULL REFERENCES decision (id),
    assertion_id  INTEGER NOT NULL REFERENCES assertion (id),
    role          TEXT NOT NULL CHECK (role IN ('won', 'beat', 'confirms', 'contradicts')),
    why           TEXT NOT NULL CHECK (length(why) > 0),
    PRIMARY KEY (decision_id, assertion_id)
);
CREATE UNIQUE INDEX decision_input_one_winner ON decision_input (decision_id) WHERE role = 'won';
CREATE INDEX decision_input_assertion ON decision_input (assertion_id);

-- A decision supersedes one about the same entity and kind; an input is about the decision's entity and kind.
CREATE TRIGGER decision_supersedes_same_key BEFORE INSERT ON decision
WHEN NEW.supersedes IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM decision WHERE id = NEW.supersedes AND entity_id = NEW.entity_id AND kind = NEW.kind)
BEGIN SELECT RAISE(ABORT, 'a decision may only supersede one about the same entity and kind'); END;

CREATE TRIGGER decision_input_same_key BEFORE INSERT ON decision_input
WHEN NOT EXISTS (
    SELECT 1 FROM decision d JOIN assertion a ON a.entity_id = d.entity_id AND a.kind = d.kind
    WHERE d.id = NEW.decision_id AND a.id = NEW.assertion_id)
BEGIN SELECT RAISE(ABORT, 'a decision input must be about the decision''s entity and kind'); END;

-- A satellite's block belongs to its own constellation.
CREATE TRIGGER satellite_block_same_constellation BEFORE INSERT ON satellite
WHEN NOT EXISTS (SELECT 1 FROM block WHERE id = NEW.block AND constellation = NEW.constellation)
BEGIN SELECT RAISE(ABORT, 'a satellite''s block must belong to its constellation'); END;

-- A retracted assertion is never a decision's input, even if the retraction lands between the API's check and the write.
CREATE TRIGGER decision_input_not_retracted BEFORE INSERT ON decision_input
WHEN EXISTS (SELECT 1 FROM retraction WHERE assertion_id = NEW.assertion_id)
BEGIN SELECT RAISE(ABORT, 'a retracted assertion cannot be a decision input'); END;

-- No two satellites hold the same PRN at the same time. A period runs from its valid_from to the satellite's next
-- valid_from for that scheme, so one row can end another and the check must see the whole batch: the API checks
-- first (for the error message), then ends every batch that writes identifiers with one insert into prn_check, whose
-- trigger checks the whole table inside the same transaction and is then dropped (RAISE(IGNORE)), so nothing is kept.
CREATE TABLE prn_check (at TEXT);
CREATE TRIGGER prn_check_overlap BEFORE INSERT ON prn_check
BEGIN
    SELECT RAISE(ABORT, 'PRN overlap: two satellites hold the same PRN at the same time')
    WHERE EXISTS (
        SELECT 1 FROM satellite_identifier a JOIN satellite_identifier b
            ON a.scheme = 'PRN' AND b.scheme = 'PRN' AND a.value = b.value AND a.svn < b.svn
        WHERE a.valid_from < ifnull((SELECT min(n.valid_from) FROM satellite_identifier n
                                     WHERE n.svn = b.svn AND n.scheme = 'PRN' AND n.valid_from > b.valid_from),
                                    '9999-12-31T23:59:59Z')
          AND b.valid_from < ifnull((SELECT min(n.valid_from) FROM satellite_identifier n
                                     WHERE n.svn = a.svn AND n.scheme = 'PRN' AND n.valid_from > a.valid_from),
                                    '9999-12-31T23:59:59Z'));
    SELECT RAISE(IGNORE);
END;

-- ------------------------------------------------------ Append only
-- A REPLACE can also collide on the hidden rowid of a table whose key is not an INTEGER PRIMARY KEY.
CREATE TRIGGER entity_no_replace_rowid BEFORE INSERT ON entity
WHEN EXISTS (SELECT 1 FROM entity WHERE rowid = NEW.rowid)
BEGIN SELECT RAISE(ABORT, 'entity: that rowid exists'); END;
CREATE TRIGGER constellation_no_replace_rowid BEFORE INSERT ON constellation
WHEN EXISTS (SELECT 1 FROM constellation WHERE rowid = NEW.rowid)
BEGIN SELECT RAISE(ABORT, 'constellation: that rowid exists'); END;
CREATE TRIGGER plane_no_replace_rowid BEFORE INSERT ON plane
WHEN EXISTS (SELECT 1 FROM plane WHERE rowid = NEW.rowid)
BEGIN SELECT RAISE(ABORT, 'plane: that rowid exists'); END;
CREATE TRIGGER slot_no_replace_rowid BEFORE INSERT ON slot
WHEN EXISTS (SELECT 1 FROM slot WHERE rowid = NEW.rowid)
BEGIN SELECT RAISE(ABORT, 'slot: that rowid exists'); END;
CREATE TRIGGER block_no_replace_rowid BEFORE INSERT ON block
WHEN EXISTS (SELECT 1 FROM block WHERE rowid = NEW.rowid)
BEGIN SELECT RAISE(ABORT, 'block: that rowid exists'); END;
CREATE TRIGGER launch_no_replace_rowid BEFORE INSERT ON launch
WHEN EXISTS (SELECT 1 FROM launch WHERE rowid = NEW.rowid)
BEGIN SELECT RAISE(ABORT, 'launch: that rowid exists'); END;
CREATE TRIGGER satellite_no_replace_rowid BEFORE INSERT ON satellite
WHEN EXISTS (SELECT 1 FROM satellite WHERE rowid = NEW.rowid)
BEGIN SELECT RAISE(ABORT, 'satellite: that rowid exists'); END;
CREATE TRIGGER source_no_replace_rowid BEFORE INSERT ON source
WHEN EXISTS (SELECT 1 FROM source WHERE rowid = NEW.rowid)
BEGIN SELECT RAISE(ABORT, 'source: that rowid exists'); END;
CREATE TRIGGER kind_no_replace_rowid BEFORE INSERT ON kind
WHEN EXISTS (SELECT 1 FROM kind WHERE rowid = NEW.rowid)
BEGIN SELECT RAISE(ABORT, 'kind: that rowid exists'); END;
CREATE TRIGGER decision_input_no_replace_rowid BEFORE INSERT ON decision_input
WHEN EXISTS (SELECT 1 FROM decision_input WHERE rowid = NEW.rowid)
BEGIN SELECT RAISE(ABORT, 'decision_input: that rowid exists'); END;

-- No key is ever taken twice, even by INSERT OR REPLACE: SQLite resolves REPLACE by deleting the old row, and with
-- recursive_triggers off (D1's default) that deletion skips the delete triggers below. BEFORE INSERT triggers run
-- before the conflict is resolved, so these refuse first. Each says which kind of refusal it is: a race (another
-- request got there first: the API asks for the same bytes again) or a conflict (refused for good).
CREATE TRIGGER run_no_replace_0 BEFORE INSERT ON run
WHEN EXISTS (SELECT 1 FROM run WHERE id = NEW.id)
BEGIN SELECT RAISE(ABORT, 'run: that id exists'); END;
CREATE TRIGGER run_no_replace_1 BEFORE INSERT ON run
WHEN EXISTS (SELECT 1 FROM run WHERE idempotency_key = NEW.idempotency_key)
BEGIN SELECT RAISE(ABORT, 'run: that idempotency_key exists'); END;
CREATE TRIGGER entity_no_replace_0 BEFORE INSERT ON entity
WHEN EXISTS (SELECT 1 FROM entity WHERE id = NEW.id)
BEGIN SELECT RAISE(ABORT, 'identity race: entity exists'); END;
CREATE TRIGGER constellation_no_replace_0 BEFORE INSERT ON constellation
WHEN EXISTS (SELECT 1 FROM constellation WHERE id = NEW.id)
BEGIN SELECT RAISE(ABORT, 'identity race: constellation exists'); END;
CREATE TRIGGER constellation_no_replace_1 BEFORE INSERT ON constellation
WHEN EXISTS (SELECT 1 FROM constellation WHERE name = NEW.name)
BEGIN SELECT RAISE(ABORT, 'identity conflict: another constellation has that name'); END;
CREATE TRIGGER plane_no_replace_0 BEFORE INSERT ON plane
WHEN EXISTS (SELECT 1 FROM plane WHERE id = NEW.id)
BEGIN SELECT RAISE(ABORT, 'identity race: plane exists'); END;
CREATE TRIGGER slot_no_replace_0 BEFORE INSERT ON slot
WHEN EXISTS (SELECT 1 FROM slot WHERE id = NEW.id)
BEGIN SELECT RAISE(ABORT, 'identity race: slot exists'); END;
CREATE TRIGGER block_no_replace_0 BEFORE INSERT ON block
WHEN EXISTS (SELECT 1 FROM block WHERE id = NEW.id)
BEGIN SELECT RAISE(ABORT, 'identity race: block exists'); END;
CREATE TRIGGER launch_no_replace_0 BEFORE INSERT ON launch
WHEN EXISTS (SELECT 1 FROM launch WHERE id = NEW.id)
BEGIN SELECT RAISE(ABORT, 'identity race: launch exists'); END;
CREATE TRIGGER satellite_no_replace_0 BEFORE INSERT ON satellite
WHEN EXISTS (SELECT 1 FROM satellite WHERE svn = NEW.svn)
BEGIN SELECT RAISE(ABORT, 'identity race: satellite exists'); END;
CREATE TRIGGER satellite_identifier_no_replace_0 BEFORE INSERT ON satellite_identifier
WHEN EXISTS (SELECT 1 FROM satellite_identifier WHERE id = NEW.id)
BEGIN SELECT RAISE(ABORT, 'satellite_identifier: that id exists'); END;
CREATE TRIGGER satellite_identifier_no_replace_1 BEFORE INSERT ON satellite_identifier
WHEN EXISTS (SELECT 1 FROM satellite_identifier WHERE svn = NEW.svn AND scheme = NEW.scheme AND ifnull(valid_from, '') = ifnull(NEW.valid_from, ''))
BEGIN SELECT RAISE(ABORT, 'identity race: that identifier period exists'); END;
CREATE TRIGGER slot_period_no_replace_0 BEFORE INSERT ON slot_period
WHEN EXISTS (SELECT 1 FROM slot_period WHERE id = NEW.id)
BEGIN SELECT RAISE(ABORT, 'slot_period: that id exists'); END;
CREATE TRIGGER slot_period_no_replace_1 BEFORE INSERT ON slot_period
WHEN EXISTS (SELECT 1 FROM slot_period WHERE svn = NEW.svn AND valid_from = NEW.valid_from)
BEGIN SELECT RAISE(ABORT, 'identity race: that slot period exists'); END;
CREATE TRIGGER source_no_replace_0 BEFORE INSERT ON source
WHEN EXISTS (SELECT 1 FROM source WHERE id = NEW.id)
BEGIN SELECT RAISE(ABORT, 'identity race: source exists'); END;
CREATE TRIGGER kind_no_replace_0 BEFORE INSERT ON kind
WHEN EXISTS (SELECT 1 FROM kind WHERE id = NEW.id)
BEGIN SELECT RAISE(ABORT, 'kind: exists'); END;
CREATE TRIGGER assertion_no_replace_0 BEFORE INSERT ON assertion
WHEN EXISTS (SELECT 1 FROM assertion WHERE id = NEW.id)
BEGIN SELECT RAISE(ABORT, 'assertion: that id exists'); END;
CREATE TRIGGER assertion_no_replace_1 BEFORE INSERT ON assertion
WHEN EXISTS (SELECT 1 FROM assertion WHERE run_id = NEW.run_id AND ref = NEW.ref)
BEGIN SELECT RAISE(ABORT, 'assertion: that ref exists in its run'); END;
CREATE TRIGGER retraction_no_replace_0 BEFORE INSERT ON retraction
WHEN EXISTS (SELECT 1 FROM retraction WHERE id = NEW.id)
BEGIN SELECT RAISE(ABORT, 'retraction: that id exists'); END;
CREATE TRIGGER retraction_no_replace_1 BEFORE INSERT ON retraction
WHEN EXISTS (SELECT 1 FROM retraction WHERE assertion_id = NEW.assertion_id)
BEGIN SELECT RAISE(ABORT, 'retraction race: that assertion is already retracted'); END;
CREATE TRIGGER decision_no_replace_0 BEFORE INSERT ON decision
WHEN EXISTS (SELECT 1 FROM decision WHERE id = NEW.id)
BEGIN SELECT RAISE(ABORT, 'decision: that id exists'); END;
CREATE TRIGGER decision_no_replace_1 BEFORE INSERT ON decision
WHEN EXISTS (SELECT 1 FROM decision WHERE run_id = NEW.run_id AND ref = NEW.ref)
BEGIN SELECT RAISE(ABORT, 'decision: that ref exists in its run'); END;
CREATE TRIGGER decision_no_replace_2 BEFORE INSERT ON decision
WHEN EXISTS (SELECT 1 FROM decision WHERE supersedes = NEW.supersedes)
BEGIN SELECT RAISE(ABORT, 'decision race: that decision is already superseded'); END;
CREATE TRIGGER decision_no_replace_3 BEFORE INSERT ON decision
WHEN EXISTS (SELECT 1 FROM decision WHERE NEW.supersedes IS NULL AND entity_id = NEW.entity_id AND kind = NEW.kind AND supersedes IS NULL)
BEGIN SELECT RAISE(ABORT, 'decision race: a first decision exists for that entity and kind'); END;
CREATE TRIGGER decision_input_no_replace_0 BEFORE INSERT ON decision_input
WHEN EXISTS (SELECT 1 FROM decision_input WHERE decision_id = NEW.decision_id AND assertion_id = NEW.assertion_id)
BEGIN SELECT RAISE(ABORT, 'decision_input: that input exists'); END;
CREATE TRIGGER decision_input_no_replace_1 BEFORE INSERT ON decision_input
WHEN EXISTS (SELECT 1 FROM decision_input WHERE NEW.role = 'won' AND decision_id = NEW.decision_id AND role = 'won')
BEGIN SELECT RAISE(ABORT, 'decision_input: that decision has its winner'); END;


CREATE TRIGGER run_no_update BEFORE UPDATE ON run BEGIN SELECT RAISE(ABORT, 'append-only: run'); END;
CREATE TRIGGER run_no_delete BEFORE DELETE ON run BEGIN SELECT RAISE(ABORT, 'append-only: run'); END;
CREATE TRIGGER entity_no_update BEFORE UPDATE ON entity BEGIN SELECT RAISE(ABORT, 'append-only: entity'); END;
CREATE TRIGGER entity_no_delete BEFORE DELETE ON entity BEGIN SELECT RAISE(ABORT, 'append-only: entity'); END;
CREATE TRIGGER constellation_no_update BEFORE UPDATE ON constellation BEGIN SELECT RAISE(ABORT, 'append-only: constellation'); END;
CREATE TRIGGER constellation_no_delete BEFORE DELETE ON constellation BEGIN SELECT RAISE(ABORT, 'append-only: constellation'); END;
CREATE TRIGGER plane_no_update BEFORE UPDATE ON plane BEGIN SELECT RAISE(ABORT, 'append-only: plane'); END;
CREATE TRIGGER plane_no_delete BEFORE DELETE ON plane BEGIN SELECT RAISE(ABORT, 'append-only: plane'); END;
CREATE TRIGGER slot_no_update BEFORE UPDATE ON slot BEGIN SELECT RAISE(ABORT, 'append-only: slot'); END;
CREATE TRIGGER slot_no_delete BEFORE DELETE ON slot BEGIN SELECT RAISE(ABORT, 'append-only: slot'); END;
CREATE TRIGGER block_no_update BEFORE UPDATE ON block BEGIN SELECT RAISE(ABORT, 'append-only: block'); END;
CREATE TRIGGER block_no_delete BEFORE DELETE ON block BEGIN SELECT RAISE(ABORT, 'append-only: block'); END;
CREATE TRIGGER launch_no_update BEFORE UPDATE ON launch BEGIN SELECT RAISE(ABORT, 'append-only: launch'); END;
CREATE TRIGGER launch_no_delete BEFORE DELETE ON launch BEGIN SELECT RAISE(ABORT, 'append-only: launch'); END;
CREATE TRIGGER satellite_no_update BEFORE UPDATE ON satellite BEGIN SELECT RAISE(ABORT, 'append-only: satellite'); END;
CREATE TRIGGER satellite_no_delete BEFORE DELETE ON satellite BEGIN SELECT RAISE(ABORT, 'append-only: satellite'); END;
CREATE TRIGGER satellite_identifier_no_update BEFORE UPDATE ON satellite_identifier BEGIN SELECT RAISE(ABORT, 'append-only: satellite_identifier'); END;
CREATE TRIGGER satellite_identifier_no_delete BEFORE DELETE ON satellite_identifier BEGIN SELECT RAISE(ABORT, 'append-only: satellite_identifier'); END;
CREATE TRIGGER slot_period_no_update BEFORE UPDATE ON slot_period BEGIN SELECT RAISE(ABORT, 'append-only: slot_period'); END;
CREATE TRIGGER slot_period_no_delete BEFORE DELETE ON slot_period BEGIN SELECT RAISE(ABORT, 'append-only: slot_period'); END;
CREATE TRIGGER source_no_update BEFORE UPDATE ON source BEGIN SELECT RAISE(ABORT, 'append-only: source'); END;
CREATE TRIGGER source_no_delete BEFORE DELETE ON source BEGIN SELECT RAISE(ABORT, 'append-only: source'); END;
CREATE TRIGGER kind_no_update BEFORE UPDATE ON kind BEGIN SELECT RAISE(ABORT, 'append-only: kind'); END;
CREATE TRIGGER kind_no_delete BEFORE DELETE ON kind BEGIN SELECT RAISE(ABORT, 'append-only: kind'); END;
CREATE TRIGGER assertion_no_update BEFORE UPDATE ON assertion BEGIN SELECT RAISE(ABORT, 'append-only: assertion'); END;
CREATE TRIGGER assertion_no_delete BEFORE DELETE ON assertion BEGIN SELECT RAISE(ABORT, 'append-only: assertion'); END;
CREATE TRIGGER retraction_no_update BEFORE UPDATE ON retraction BEGIN SELECT RAISE(ABORT, 'append-only: retraction'); END;
CREATE TRIGGER retraction_no_delete BEFORE DELETE ON retraction BEGIN SELECT RAISE(ABORT, 'append-only: retraction'); END;
CREATE TRIGGER decision_no_update BEFORE UPDATE ON decision BEGIN SELECT RAISE(ABORT, 'append-only: decision'); END;
CREATE TRIGGER decision_no_delete BEFORE DELETE ON decision BEGIN SELECT RAISE(ABORT, 'append-only: decision'); END;
CREATE TRIGGER decision_input_no_update BEFORE UPDATE ON decision_input BEGIN SELECT RAISE(ABORT, 'append-only: decision_input'); END;
CREATE TRIGGER decision_input_no_delete BEFORE DELETE ON decision_input BEGIN SELECT RAISE(ABORT, 'append-only: decision_input'); END;
CREATE TRIGGER prn_check_no_update BEFORE UPDATE ON prn_check BEGIN SELECT RAISE(ABORT, 'append-only: prn_check'); END;
CREATE TRIGGER prn_check_no_delete BEFORE DELETE ON prn_check BEGIN SELECT RAISE(ABORT, 'append-only: prn_check'); END;
