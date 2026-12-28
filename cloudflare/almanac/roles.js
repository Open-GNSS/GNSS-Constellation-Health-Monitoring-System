// Role and export policy for the Almanac Worker.
// Keep this file declarative so tests can assert policy without HTTP wiring.

export const ROLE_CONFIG = {
  status: {
    secret: "TOKEN_STATUS",
    engine: "status",
    writes: new Set(["assertions"]),
    assertionKinds: new Set(["operating_status", "lifecycle_phase"]),
  },
  risk: {
    secret: "TOKEN_RISK",
    engine: "risk",
    writes: new Set(["assertions"]),
    assertionKinds: new Set(["risk"]),
  },
  registry: {
    secret: "TOKEN_REGISTRY",
    engine: "registry",
    writes: new Set(["identity", "assertions", "retractions", "files"]),   // files: PUT and POST /v1/files (files.js)
    assertionKinds: null,
  },
  decider: {
    secret: "TOKEN_DECIDER",
    engine: "decider",
    writes: new Set(["decisions"]),
    assertionKinds: null,
  },
  news: {
    secret: "TOKEN_NEWS",
    engine: "news",
    writes: new Set(["news_readings"]),
    assertionKinds: null,
  },
  export: {
    secret: "TOKEN_EXPORT",
    engine: "export",
    writes: new Set(),
    assertionKinds: null,
  },
};

export const WRITE_SECTIONS = ["identity", "assertions", "decisions", "retractions", "news_readings"];

// FK-safe export order from migrations/0001_core.sql.
export const EXPORT_TABLES = [
  "run",
  "entity",
  "constellation",
  "plane",
  "slot",
  "block",
  "launch",
  "satellite",
  "satellite_identifier",
  "slot_period",
  "source",
  "kind",
  "assertion",
  "decision",
  "decision_input",
  "retraction",   // after decision_input: a retraction made after a decision must not block restoring its inputs
  "news_reading",
];
