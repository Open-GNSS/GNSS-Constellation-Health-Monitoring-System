import { MAX_READINGS, checkReadings, readingInserts } from "./readings.js";
import { rateLimit } from "./reads.js";
import { ROLE_CONFIG, WRITE_SECTIONS } from "./roles.js";
import { ensureSnapshotAtLeastVersion, isoNow, publishSnapshot, sha256Hex } from "./snapshot.js";

const MAX_BODY_BYTES = 1_900_000;   // below D1's 2,000,000-byte row limit: a body D1 could not store is refused, never retried
const MAX_ROWS = 5000;
const PRINTABLE_KEY_RE = /^[\x20-\x7E]{1,200}$/;
const HEX64_RE = /^[0-9a-f]{64}$/;
const ISO_UTC_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/;
const BASIS_VALUES = new Set(["reported", "measured", "projected", "person"]);
const DECISION_INPUT_ROLES = new Set(["won", "beat", "confirms", "contradicts"]);

const TOP_FIELDS = ["idempotency_key", "run", "identity", "assertions", "decisions", "retractions", "news_readings"];
const RUN_FIELDS = ["job", "code_version", "started_at", "finished_at", "result"];
const IDENTITY_FIELDS = ["constellations", "planes", "slots", "blocks", "launches", "satellites", "identifiers", "slot_periods", "sources"];

const IDENTITY_ITEM_FIELDS = {
  constellations: ["id", "name"],
  planes: ["id", "constellation", "name", "orbit_class", "inclination_deg", "node_deg"],
  slots: ["id", "plane", "name", "longitude_deg"],
  blocks: ["id", "constellation"],
  launches: ["id", "launched_on"],
  satellites: ["svn", "constellation", "block", "launch", "name"],
  identifiers: ["svn", "scheme", "value", "valid_from"],
  slot_periods: ["svn", "slot", "valid_from"],
  sources: ["id", "name", "origin"],
};

// Types of the fields that reach the database, checked before anything is bound (an object would be a 500, and 1
// and "1" would collide once stored as text). text: a non-empty string; int: a positive integer; "?" may be null.
const FIELD_TYPES = {
  assertion: { ref: "text", entity: "text", kind: "text", valid_from: "text", valid_to: "text?", observed_at: "text",
    basis: "text", method: "text?", source: "text", evidence: "text", evidence_sha256: "text?" },
  decision: { ref: "text", entity: "text", kind: "text", valid_from: "text", rule: "text", rule_version: "text", supersedes: "int?" },
  input: { assertion: "int", role: "text", why: "text" },
  retraction: { assertion: "int", reason: "text", by: "text", pr_url: "text?" },
};

function checkTypes(row, types, path, problems) {
  if (!row || typeof row !== "object") return;
  for (const [field, type] of Object.entries(types)) {
    const value = row[field];
    if (value === undefined || (value === null && type.endsWith("?"))) continue;
    const ok = type.startsWith("int") ? Number.isInteger(value) && value > 0 : typeof value === "string";
    if (!ok) problems.push(`${path}.${field}: must be ${type.startsWith("int") ? "a positive integer" : "text"}${type.endsWith("?") ? " or null" : ""}`);
  }
}

// Required per identity section; every other listed field may be null or left out.
const IDENTITY_REQUIRED = {
  constellations: ["id", "name"],
  planes: ["id", "constellation", "name"],
  slots: ["id", "plane", "name"],
  blocks: ["id", "constellation"],
  launches: ["id"],
  satellites: ["svn", "constellation", "block"],
  identifiers: ["svn", "scheme", "value", "valid_from"],
  slot_periods: ["svn", "slot", "valid_from"],
  sources: ["id", "name", "origin"],
};
// Fields that must be non-empty text when present (and are not null); numbers must be finite numbers.
const IDENTITY_TEXT = ["id", "name", "constellation", "plane", "block", "launch", "svn", "scheme", "origin", "orbit_class"];
const IDENTITY_NUMBERS = ["inclination_deg", "node_deg", "longitude_deg"];
const SVN_RE = /^[CEGIJR](\d{3}|-[1-9]\d*)$/;
const isText = (value) => typeof value === "string" && value.length > 0;

// The forms the schema requires of identity keys (migration 0001), refused before writing (422) with a reason.
function checkIdentityForms(section, row, path, problems) {
  const form = {
    constellations: () => /^[CEGIJR]$/.test(row.id) || "must be an SVN letter: C, E, G, I, J or R",
    planes: () => row.id === `${row.constellation}/${row.name}` || "must be constellation/name",
    slots: () => row.id === `${row.plane}/${row.name}` || "must be plane/name",
    launches: () => /^[12][0-9]{3}-[0-9]{3}$/.test(row.id) || "must be a COSPAR launch designator (2016-030)",
    sources: () => /^[a-z0-9-]+$/.test(row.id) || "must be lowercase letters, digits and hyphens",
  }[section];
  const verdict = form && typeof row.id === "string" ? form() : true;
  if (verdict !== true) problems.push(`${path}.id: '${row.id}' ${verdict}`);
}

function checkIdentityTypes(section, row, path, problems) {
  for (const field of IDENTITY_TEXT) {
    if (row[field] != null && !isText(row[field])) problems.push(`${path}.${field}: must be text`);
  }
  for (const field of IDENTITY_NUMBERS) {
    if (row[field] != null && !(typeof row[field] === "number" && Number.isFinite(row[field]))) problems.push(`${path}.${field}: must be a finite number or null`);
  }
  if (section === "identifiers") {
    if (row.value !== null && !isText(row.value)) problems.push(`${path}.value: must be text or null (a PRN is text, 'E18')`);
    if (row.scheme === "PRN" && row.valid_from === null) problems.push(`${path}.valid_from: a PRN period needs its start`);
    if (row.scheme !== "PRN" && row.value === null) problems.push(`${path}.value: only a PRN period ends with null; a ${row.scheme} number is text`);
  }
  if (section === "planes" && row.orbit_class != null && !["MEO", "IGSO", "GEO"].includes(row.orbit_class)) problems.push(`${path}.orbit_class: must be MEO, IGSO or GEO`);
  for (const field of ["valid_from", "launched_on"]) {   // times: text (checked as UTC later) or null where allowed
    if (row[field] != null && typeof row[field] !== "string") problems.push(`${path}.${field}: must be a UTC time as text`);
  }
  if (section === "slot_periods" && row.slot !== null && !isText(row.slot)) problems.push(`${path}.slot: must be text or null`);
  if (section === "satellites" && isText(row.svn) && (!SVN_RE.test(row.svn) || row.svn[0] !== row.constellation)) {
    problems.push(`${path}.svn: '${row.svn}' must be the constellation's letter and three digits, or a sighting's letter-dash-number`);
  }
}

const ASSERTION_FIELDS = ["ref", "entity", "kind", "value", "valid_from", "valid_to", "observed_at", "basis", "method", "source", "evidence", "evidence_sha256"];
const DECISION_FIELDS = ["ref", "entity", "kind", "value", "valid_from", "rule", "rule_version", "supersedes", "inputs"];
const DECISION_INPUT_FIELDS = ["assertion", "role", "why"];
const RETRACTION_FIELDS = ["assertion", "reason", "by", "pr_url"];

const json = (status, body, extraHeaders = {}) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json", ...extraHeaders } });

const rows = (batchResult, index) => batchResult[index]?.results ?? [];

export function checkFields(value, allowed, required, path, badRequestProblems) {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    badRequestProblems.push(`${path}: must be an object`);
    return;
  }
  for (const key of Object.keys(value)) {
    if (!allowed.includes(key)) badRequestProblems.push(`${path}.${key}: unknown field`);
  }
  for (const key of required) {
    if (!(key in value)) badRequestProblems.push(`${path}.${key}: missing field`);
  }
}

export function parseIso(text) {
  if (typeof text !== "string" || !ISO_UTC_RE.test(text)) return null;
  const value = Date.parse(text);
  if (Number.isNaN(value) || new Date(value).toISOString().slice(0, 19) + "Z" !== text) return null;   // 30 Feb is not 2 Mar
  return value;
}

export function checkTime(path, text, nowMs, problems) {
  const value = parseIso(text);
  if (value === null) {
    problems.push(`${path}: must be UTC YYYY-MM-DDTHH:MM:SSZ`);
    return null;
  }
  if (value > nowMs + 5 * 60_000) problems.push(`${path}: must not be more than 5 minutes in the future`);
  return value;
}

function asArray(path, value, badRequestProblems) {
  if (value === undefined) return [];
  if (!Array.isArray(value)) {
    badRequestProblems.push(`${path}: must be an array`);
    return [];
  }
  return value;
}

function entityKey(entity, kind) {
  return `${entity}\u0000${kind}`;
}

function normalizeNullable(value) {
  return value ?? null;
}

function compareSame(existing, expectedFields, row) {
  for (const [dbField, payloadField = dbField] of expectedFields) {
    if (normalizeNullable(existing[dbField]) !== normalizeNullable(row[payloadField])) return false;
  }
  return true;
}

function buildPeriods(identifierRows) {
  const bySatellite = new Map();
  for (const row of identifierRows) {
    if (row.scheme !== "PRN") continue;   // a null value ends the period before it, so it stays in the ordering
    if (!bySatellite.has(row.svn)) bySatellite.set(row.svn, []);
    bySatellite.get(row.svn).push(row);
  }

  const periods = [];
  for (const [svn, parts] of bySatellite.entries()) {
    parts.sort((a, b) => (a.valid_from ?? "").localeCompare(b.valid_from ?? ""));
    for (let i = 0; i < parts.length; i += 1) {
      const start = parts[i].valid_from;
      const end = i + 1 < parts.length ? parts[i + 1].valid_from : null;
      if (parts[i].value != null) periods.push({ svn, value: parts[i].value, start, end });
    }
  }
  return periods;
}

function overlaps(aStart, aEnd, bStart, bEnd) {
  const startA = aStart ?? "0000-00-00T00:00:00Z";
  const startB = bStart ?? "0000-00-00T00:00:00Z";
  const endA = aEnd ?? "9999-12-31T23:59:59Z";
  const endB = bEnd ?? "9999-12-31T23:59:59Z";
  return startA < endB && startB < endA;
}

async function buildReceipt(env, runRow, replayed, snapshotPointer) {
  const batch = await env.DB.batch([
    env.DB.prepare("SELECT ref, id FROM assertion WHERE run_id = ? ORDER BY id").bind(runRow.id),
    env.DB.prepare("SELECT ref, id FROM decision WHERE run_id = ? ORDER BY id").bind(runRow.id),
  ]);
  const assertions = Object.fromEntries(rows(batch, 0).map((row) => [row.ref, row.id]));
  const decisions = Object.fromEntries(rows(batch, 1).map((row) => [row.ref, row.id]));
  return {
    run_id: runRow.id,
    rows_written: runRow.rows_written,
    replayed,
    assertions,
    decisions,
    snapshot: {
      version: snapshotPointer.version,
      sha256: snapshotPointer.sha256,
    },
  };
}

async function replayIfExists(env, idempotencyKey, requestSha256, engine) {
  const runRow = await env.DB.prepare("SELECT id, engine, request_sha256, rows_written FROM run WHERE idempotency_key = ?").bind(idempotencyKey).first();
  if (!runRow) return null;
  if (runRow.request_sha256 !== requestSha256 || runRow.engine !== engine) {
    return json(409, { error: "conflict", problem: "idempotency_key already exists with different content" });
  }
  const pointer = await publishing(ensureSnapshotAtLeastVersion(env, runRow.id));
  const receipt = await buildReceipt(env, runRow, true, pointer);
  return json(200, receipt);
}

function roleSections(payload) {
  return WRITE_SECTIONS.filter((section) => section in payload);
}

// Storage (D1, R2) failing, a dropped connection included (a TypeError in the runtime), is marked as such, so the one
// classifier below never mistakes it for the request's fault.
class StorageError extends Error {}
export const storage = (promise) => promise.catch((error) => { throw new StorageError(String(error?.message ?? error)); });
function guardDb(db) {
  const statement = (inner) => ({ inner, bind: (...values) => statement(inner.bind(...values)),
    first: (...args) => storage(inner.first(...args)), all: () => storage(inner.all()), run: () => storage(inner.run()) });
  return { prepare: (sql) => statement(db.prepare(sql)), batch: (list) => storage(db.batch(list.map((item) => item.inner ?? item))) };
}
// Publishing after the commit (R2 reads and writes, reading their bodies, losing the pointer race): any failure is
// retried with the same bytes, which publishes and answers the receipt. Never a refusal of a batch already written.
class PublishError extends Error {}
const publishing = (promise) => promise.catch((error) => { throw new PublishError(String(error?.message ?? error)); });
const guardBucket = (bucket) => ({ get: (...args) => storage(bucket.get(...args)), put: (...args) => storage(bucket.put(...args)) });

// The one place a failure becomes an answer (answers.json says what each means and what the client does with it).
export function classify(error) {
  const message = String(error?.message ?? error).slice(0, 300);
  if (error instanceof PublishError) {
    return json(503, { error: "unavailable", problem: `snapshot publish failed; send the same request again (${message})` }, { "Retry-After": "5" });
  }
  if (error instanceof StorageError) {
    // The database refusing the rows (migration 0001's triggers and constraints name each): a race or a rule.
    if (/decision race:/.test(message)) return json(409, { error: "conflict", problem: "another decision write won the race for this entity and kind" });
    if (/identity race:/.test(message)) return json(503, { error: "unavailable", problem: "identity changed during this write; send the same request again" }, { "Retry-After": "1" });
    if (/constraint|PRN overlap|retracted|must belong|identity conflict|retraction race|: that |SQLITE_CONSTRAINT/i.test(message)) {
      return json(422, { error: "refused", problems: [`refused by the database: ${message}`] });
    }
    return json(503, { error: "unavailable", problem: `storage failed for now; send the same request again (${message})` }, { "Retry-After": "5" });
  }
  if (error instanceof TypeError || error instanceof RangeError) {   // the request's own values broke a check
    return json(400, { error: "bad_request", problem: `a value is not of the type the contract gives it (${message})` });
  }
  return json(500, { error: "internal_error", problem: message });
}

// Every answer to a write passes through classify; and before any refusal, an identical copy that committed while this
// one was being checked answers with its receipt (the client would otherwise set aside a batch that was written).
export async function handleWrite(request, env, roleName) {
  // The size is checked before the body is held twice: a body over the limit is refused, never a Worker out of memory.
  const tooBig = json(400, { error: "bad_request", problem: "request body exceeds 1,900,000 bytes" });
  if (Number(request.headers.get("Content-Length") ?? 0) > MAX_BODY_BYTES) return tooBig;
  const raw = await request.arrayBuffer();
  if (raw.byteLength > MAX_BODY_BYTES) return tooBig;
  const guarded = { ...env, DB: guardDb(env.DB), SNAPSHOTS: guardBucket(env.SNAPSHOTS) };
  let response;
  try {
    response = await writeChecked(request, raw, guarded, roleName);
  } catch (error) {
    response = classify(error);
  }
  if ([409, 413, 422].includes(response.status)) {
    let key;
    try { key = JSON.parse(new TextDecoder().decode(raw))?.idempotency_key; } catch { key = undefined; }
    if (typeof key === "string") {
      try {
        const again = await replayIfExists(guarded, key, await sha256Hex(new Uint8Array(raw)), ROLE_CONFIG[roleName]?.engine);
        if (again) return again;   // its receipt, or 409 for the same key with other bytes
      } catch (error) {
        return classify(error);
      }
    }
  }
  return response;
}

async function writeChecked(request, rawBody, env, roleName) {
  const role = ROLE_CONFIG[roleName];
  if (!role || roleName === "export") return json(403, { error: "forbidden", problem: "token may not write to /v1/write" });

  const now = isoNow();
  const nowMs = Date.parse(now);
  const badRequestProblems = [];
  const refusedProblems = [];

  const requestSha256 = await sha256Hex(new Uint8Array(rawBody));
  let payload;
  try {
    payload = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(rawBody));   // bad bytes are refused, not replaced
  } catch {
    return json(400, { error: "bad_request", problem: "body is not valid JSON (UTF-8)" });
  }

  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    return json(400, { error: "bad_request", problem: "body must be a JSON object" });
  }
  checkFields(payload, TOP_FIELDS, ["idempotency_key", "run"], "body", badRequestProblems);
  if (typeof payload.idempotency_key !== "string" || !PRINTABLE_KEY_RE.test(payload.idempotency_key)) {
    badRequestProblems.push("idempotency_key: must be 1-200 printable characters");
  }
  checkFields(payload.run, RUN_FIELDS, RUN_FIELDS, "run", badRequestProblems);
  if (badRequestProblems.length) return json(400, { error: "bad_request", problems: badRequestProblems });

  // Authorise before anything else, replays included: a replay may not carry what this token could not write.
  const sentSections = roleSections(payload);
  for (const section of sentSections) {
    if (!role.writes.has(section)) {
      return json(403, { error: "forbidden", problem: `${roleName} token may not write section '${section}'` });
    }
  }
  if (role.assertionKinds && Array.isArray(payload.assertions)) {
    const refused = payload.assertions.find((row) => !role.assertionKinds.has(row?.kind));
    if (refused) return json(403, { error: "forbidden", problem: `${roleName} token may not write assertions of kind ${JSON.stringify(refused?.kind ?? null)}` });
  }

  if (roleName === "news") {
    const limited = await rateLimit(request, env.NEWS_WRITES);   // a leaked token cannot fill the database quickly
    if (limited) return limited;
  }

  const replayed = await replayIfExists(env, payload.idempotency_key, requestSha256, role.engine);
  if (replayed) return replayed;

  const identity = "identity" in payload ? payload.identity : {};   // a null section is a wrong type: 400
  checkFields(identity, IDENTITY_FIELDS, [], "identity", badRequestProblems);
  const identityRows = {
    constellations: asArray("identity.constellations", identity.constellations, badRequestProblems),
    planes: asArray("identity.planes", identity.planes, badRequestProblems),
    slots: asArray("identity.slots", identity.slots, badRequestProblems),
    blocks: asArray("identity.blocks", identity.blocks, badRequestProblems),
    launches: asArray("identity.launches", identity.launches, badRequestProblems),
    satellites: asArray("identity.satellites", identity.satellites, badRequestProblems),
    identifiers: asArray("identity.identifiers", identity.identifiers, badRequestProblems),
    slot_periods: asArray("identity.slot_periods", identity.slot_periods, badRequestProblems),
    sources: asArray("identity.sources", identity.sources, badRequestProblems),
  };
  const assertions = asArray("assertions", payload.assertions, badRequestProblems);
  const decisions = asArray("decisions", payload.decisions, badRequestProblems);
  const retractions = asArray("retractions", payload.retractions, badRequestProblems);
  const readings = asArray("news_readings", payload.news_readings, badRequestProblems);
  if (readings.length > MAX_READINGS) return json(413, { error: "too_large", problem: `more than ${MAX_READINGS} news readings in one request` });
  checkReadings(readings, nowMs, badRequestProblems, refusedProblems);
  if (badRequestProblems.length) return json(400, { error: "bad_request", problems: badRequestProblems });

  const rowCount =
    identityRows.constellations.length +
    identityRows.planes.length +
    identityRows.slots.length +
    identityRows.blocks.length +
    identityRows.launches.length +
    identityRows.satellites.length +
    identityRows.identifiers.length +
    identityRows.slot_periods.length +
    identityRows.sources.length +
    assertions.length +
    decisions.length +
    decisions.reduce((sum, row) => sum + (Array.isArray(row?.inputs) ? row.inputs.length : 0), 0) +
    retractions.length +
    readings.length;
  if (rowCount > MAX_ROWS) return json(413, { error: "too_large", problem: "more than 5000 rows in one request" });

  const runResult = payload.run.result;
  if (runResult !== "ok" && runResult !== "failed") refusedProblems.push("run.result: must be ok or failed");
  if (runResult === "failed" && rowCount > 0) refusedProblems.push("run.result: a failed run carries no rows");
  checkTime("run.started_at", payload.run.started_at, nowMs, refusedProblems);
  checkTime("run.finished_at", payload.run.finished_at, nowMs, refusedProblems);
  if (typeof payload.run.started_at === "string" && typeof payload.run.finished_at === "string" && payload.run.finished_at < payload.run.started_at) {
    refusedProblems.push("run.finished_at: must be at or after run.started_at");
  }
  if (typeof payload.run.job !== "string" || payload.run.job.length < 1) refusedProblems.push("run.job: must be a non-empty string");
  if (typeof payload.run.code_version !== "string" || payload.run.code_version.length < 1) refusedProblems.push("run.code_version: must be a non-empty string");

  const lookup = await env.DB.batch([
    env.DB.prepare("SELECT id, type FROM entity"),
    env.DB.prepare("SELECT id, entity_types, value_type, allowed_values FROM kind"),
    env.DB.prepare("SELECT id, name, origin FROM source"),
    // Only the assertions this request names (decision inputs, retractions): the table grows every day.
    env.DB.prepare("SELECT id, entity_id, kind, value, source_id, observed_at, evidence FROM assertion WHERE id IN (SELECT value FROM json_each(?))")
      .bind(JSON.stringify([...decisions.flatMap((row) => (Array.isArray(row?.inputs) ? row.inputs.map((input) => input?.assertion) : [])),
        ...retractions.map((row) => row?.assertion)].filter((id) => Number.isInteger(id)))),
    env.DB.prepare("SELECT assertion_id FROM retraction WHERE assertion_id IN (SELECT value FROM json_each(?))")
      .bind(JSON.stringify([...decisions.flatMap((row) => (Array.isArray(row?.inputs) ? row.inputs.map((input) => input?.assertion) : [])),
        ...retractions.map((row) => row?.assertion)].filter((id) => Number.isInteger(id)))),
    env.DB.prepare("SELECT d.id, d.entity_id, d.kind FROM decision d LEFT JOIN decision newer ON newer.supersedes = d.id WHERE newer.id IS NULL"),
    env.DB.prepare("SELECT id, name FROM constellation"),
    env.DB.prepare("SELECT id, constellation, name, orbit_class, inclination_deg, node_deg FROM plane"),
    env.DB.prepare("SELECT id, plane, name, longitude_deg FROM slot"),
    env.DB.prepare("SELECT id, constellation FROM block"),
    env.DB.prepare("SELECT id, launched_on FROM launch"),
    env.DB.prepare("SELECT svn, constellation, block, launch, name FROM satellite"),
    env.DB.prepare("SELECT svn, scheme, value, valid_from FROM satellite_identifier"),
    env.DB.prepare("SELECT svn, slot, valid_from FROM slot_period"),
  ]);

  const entityTypeById = new Map(rows(lookup, 0).map((row) => [row.id, row.type]));
  const kindById = new Map(rows(lookup, 1).map((row) => [row.id, row]));
  const sourceById = new Map(rows(lookup, 2).map((row) => [row.id, row]));
  const assertionById = new Map(rows(lookup, 3).map((row) => [row.id, row]));
  const retractedAssertionIds = new Set(rows(lookup, 4).map((row) => row.assertion_id));
  const currentDecisionByKey = new Map(rows(lookup, 5).map((row) => [entityKey(row.entity_id, row.kind), row.id]));

  const existing = {
    constellations: new Map(rows(lookup, 6).map((row) => [row.id, row])),
    planes: new Map(rows(lookup, 7).map((row) => [row.id, row])),
    slots: new Map(rows(lookup, 8).map((row) => [row.id, row])),
    blocks: new Map(rows(lookup, 9).map((row) => [row.id, row])),
    launches: new Map(rows(lookup, 10).map((row) => [row.id, row])),
    satellites: new Map(rows(lookup, 11).map((row) => [row.svn, row])),
    identifiers: new Map(rows(lookup, 12).map((row) => [`${row.svn}\u0000${row.scheme}\u0000${row.valid_from ?? ""}`, row])),
    slotPeriods: new Map(rows(lookup, 13).map((row) => [`${row.svn}\u0000${row.valid_from}`, row])),
    identifierRows: rows(lookup, 12),
  };

  const pendingEntities = new Map();
  const toInsert = {
    entities: [],
    constellations: [],
    planes: [],
    slots: [],
    blocks: [],
    launches: [],
    satellites: [],
    identifiers: [],
    slotPeriods: [],
    sources: [],
    assertions: [],
    retractions: [],
    decisions: [],
    decisionInputs: [],
  };

  const registerEntity = (id, type) => {
    const held = pendingEntities.get(id) ?? entityTypeById.get(id);
    if (held !== undefined && held !== type) {
      refusedProblems.push(`identity: '${id}' is already a ${held}, so it cannot also be a ${type}`);
      return;
    }
    pendingEntities.set(id, type);
    toInsert.entities.push({ id, type });
  };

  for (const [section, list] of Object.entries(identityRows)) {
    for (let index = 0; index < list.length; index += 1) {
      checkFields(list[index], IDENTITY_ITEM_FIELDS[section], IDENTITY_REQUIRED[section], `identity.${section}[${index}]`, badRequestProblems);
      if (list[index] && typeof list[index] === "object") {
        const before = badRequestProblems.length;
        checkIdentityTypes(section, list[index], `identity.${section}[${index}]`, badRequestProblems);
        if (badRequestProblems.length === before) checkIdentityForms(section, list[index], `identity.${section}[${index}]`, refusedProblems);
      }
    }
  }
  for (let index = 0; index < assertions.length; index += 1) {
    checkFields(assertions[index], ASSERTION_FIELDS, ["ref", "entity", "kind", "value", "valid_from", "observed_at", "basis", "source", "evidence"], `assertions[${index}]`, badRequestProblems);
    checkTypes(assertions[index], FIELD_TYPES.assertion, `assertions[${index}]`, badRequestProblems);
  }
  for (let index = 0; index < decisions.length; index += 1) {
    checkFields(decisions[index], DECISION_FIELDS, DECISION_FIELDS, `decisions[${index}]`, badRequestProblems);
    checkTypes(decisions[index], FIELD_TYPES.decision, `decisions[${index}]`, badRequestProblems);
    const inputs = asArray(`decisions[${index}].inputs`, decisions[index]?.inputs, badRequestProblems);
    for (let inputIndex = 0; inputIndex < inputs.length; inputIndex += 1) {
      checkFields(inputs[inputIndex], DECISION_INPUT_FIELDS, DECISION_INPUT_FIELDS, `decisions[${index}].inputs[${inputIndex}]`, badRequestProblems);
      checkTypes(inputs[inputIndex], FIELD_TYPES.input, `decisions[${index}].inputs[${inputIndex}]`, badRequestProblems);
    }
  }
  for (let index = 0; index < retractions.length; index += 1) {
    checkFields(retractions[index], RETRACTION_FIELDS, ["assertion", "reason", "by"], `retractions[${index}]`, badRequestProblems);
    checkTypes(retractions[index], FIELD_TYPES.retraction, `retractions[${index}]`, badRequestProblems);
  }
  if (badRequestProblems.length) return json(400, { error: "bad_request", problems: badRequestProblems });

  const knownConstellations = new Set(existing.constellations.keys());
  for (let index = 0; index < identityRows.constellations.length; index += 1) {
    const row = identityRows.constellations[index];
    const current = existing.constellations.get(row.id);
    if (current) {
      if (!compareSame(current, [["name"]], row)) refusedProblems.push(`identity.constellations[${index}]: '${row.id}' exists with different content`);
      knownConstellations.add(row.id);
      continue;
    }
    toInsert.constellations.push(row);
    existing.constellations.set(row.id, row);
    registerEntity(row.id, "constellation");
    knownConstellations.add(row.id);
  }

  const knownPlanes = new Set(existing.planes.keys());
  for (let index = 0; index < identityRows.planes.length; index += 1) {
    const row = identityRows.planes[index];
    if (!knownConstellations.has(row.constellation)) refusedProblems.push(`identity.planes[${index}].constellation: no constellation '${row.constellation}'`);
    const current = existing.planes.get(row.id);
    if (current) {
      if (!compareSame(current, [["constellation"], ["name"], ["orbit_class"], ["inclination_deg"], ["node_deg"]], row)) {
        refusedProblems.push(`identity.planes[${index}]: '${row.id}' exists with different content`);
      }
      knownPlanes.add(row.id);
      continue;
    }
    toInsert.planes.push(row);
    existing.planes.set(row.id, row);
    registerEntity(row.id, "plane");
    knownPlanes.add(row.id);
  }

  const knownSlots = new Set(existing.slots.keys());
  for (let index = 0; index < identityRows.slots.length; index += 1) {
    const row = identityRows.slots[index];
    if (!knownPlanes.has(row.plane)) refusedProblems.push(`identity.slots[${index}].plane: no plane '${row.plane}'`);
    const current = existing.slots.get(row.id);
    if (current) {
      if (!compareSame(current, [["plane"], ["name"], ["longitude_deg"]], row)) refusedProblems.push(`identity.slots[${index}]: '${row.id}' exists with different content`);
      knownSlots.add(row.id);
      continue;
    }
    toInsert.slots.push(row);
    existing.slots.set(row.id, row);
    registerEntity(row.id, "slot");
    knownSlots.add(row.id);
  }

  const knownBlocks = new Set(existing.blocks.keys());
  for (let index = 0; index < identityRows.blocks.length; index += 1) {
    const row = identityRows.blocks[index];
    if (!knownConstellations.has(row.constellation)) refusedProblems.push(`identity.blocks[${index}].constellation: no constellation '${row.constellation}'`);
    const current = existing.blocks.get(row.id);
    if (current) {
      if (!compareSame(current, [["constellation"]], row)) refusedProblems.push(`identity.blocks[${index}]: '${row.id}' exists with different content`);
      knownBlocks.add(row.id);
      continue;
    }
    toInsert.blocks.push(row);
    existing.blocks.set(row.id, row);
    knownBlocks.add(row.id);
  }

  const knownLaunches = new Set(existing.launches.keys());
  for (let index = 0; index < identityRows.launches.length; index += 1) {
    const row = identityRows.launches[index];
    if (row.launched_on != null) checkTime(`identity.launches[${index}].launched_on`, row.launched_on, nowMs, refusedProblems);
    const current = existing.launches.get(row.id);
    if (current) {
      if (!compareSame(current, [["launched_on"]], row)) refusedProblems.push(`identity.launches[${index}]: '${row.id}' exists with different content`);
      knownLaunches.add(row.id);
      continue;
    }
    toInsert.launches.push(row);
    existing.launches.set(row.id, row);
    knownLaunches.add(row.id);
  }

  const knownSatellites = new Set(existing.satellites.keys());
  const satelliteConstellation = new Map(rows(lookup, 11).map((row) => [row.svn, row.constellation]));
  for (let index = 0; index < identityRows.satellites.length; index += 1) {
    const row = identityRows.satellites[index];
    if (!knownConstellations.has(row.constellation)) refusedProblems.push(`identity.satellites[${index}].constellation: no constellation '${row.constellation}'`);
    if (!knownBlocks.has(row.block)) refusedProblems.push(`identity.satellites[${index}].block: no block '${row.block}'`);
    else if (existing.blocks.get(row.block)?.constellation !== row.constellation) {
      refusedProblems.push(`identity.satellites[${index}].block: '${row.block}' belongs to another constellation`);
    }
    if (row.launch && !knownLaunches.has(row.launch)) refusedProblems.push(`identity.satellites[${index}].launch: no launch '${row.launch}'`);
    const current = existing.satellites.get(row.svn);
    if (current) {
      if (!compareSame(current, [["constellation"], ["block"], ["launch"], ["name"]], row)) refusedProblems.push(`identity.satellites[${index}]: '${row.svn}' exists with different content`);
      knownSatellites.add(row.svn);
      satelliteConstellation.set(row.svn, current.constellation);
      continue;
    }
    toInsert.satellites.push(row);
    existing.satellites.set(row.svn, row);
    registerEntity(row.svn, "satellite");
    knownSatellites.add(row.svn);
    satelliteConstellation.set(row.svn, row.constellation);
  }

  const seenIdentifierKeys = new Set();
  for (let index = 0; index < identityRows.identifiers.length; index += 1) {
    const row = identityRows.identifiers[index];
    const key = `${row.svn}\u0000${row.scheme}\u0000${row.valid_from ?? ""}`;
    seenIdentifierKeys.add(key);   // a repeat is compared below with the first, like a stored row
    if (!knownSatellites.has(row.svn)) refusedProblems.push(`identity.identifiers[${index}].svn: no satellite '${row.svn}'`);
    if (!["PRN", "NORAD", "COSPAR"].includes(row.scheme)) refusedProblems.push(`identity.identifiers[${index}].scheme: must be PRN, NORAD or COSPAR`);
    if (row.valid_from !== null) checkTime(`identity.identifiers[${index}].valid_from`, row.valid_from, nowMs, refusedProblems);
    const current = existing.identifiers.get(key);
    if (current) {
      if (!compareSame(current, [["svn"], ["scheme"], ["value"], ["valid_from"]], row)) refusedProblems.push(`identity.identifiers[${index}]: '${key}' exists with different content`);
      continue;
    }
    toInsert.identifiers.push(row);
    existing.identifiers.set(key, row);
  }

  const seenSlotPeriodKeys = new Set();
  for (let index = 0; index < identityRows.slot_periods.length; index += 1) {
    const row = identityRows.slot_periods[index];
    const key = `${row.svn}\u0000${row.valid_from}`;
    seenSlotPeriodKeys.add(key);   // a repeat is compared below with the first, like a stored row
    if (!knownSatellites.has(row.svn)) refusedProblems.push(`identity.slot_periods[${index}].svn: no satellite '${row.svn}'`);
    checkTime(`identity.slot_periods[${index}].valid_from`, row.valid_from, nowMs, refusedProblems);
    if (row.slot !== null && !knownSlots.has(row.slot)) refusedProblems.push(`identity.slot_periods[${index}].slot: no slot '${row.slot}'`);
    if (row.slot !== null) {
      const satConstellation = satelliteConstellation.get(row.svn);
      if (satConstellation && !row.slot.startsWith(`${satConstellation}/`)) {
        refusedProblems.push(`identity.slot_periods[${index}].slot: slot '${row.slot}' is outside satellite '${row.svn}' constellation`);
      }
    }
    const current = existing.slotPeriods.get(key);
    if (current) {
      if (!compareSame(current, [["svn"], ["slot"], ["valid_from"]], row)) refusedProblems.push(`identity.slot_periods[${index}]: '${key}' exists with different content`);
      continue;
    }
    toInsert.slotPeriods.push(row);
    existing.slotPeriods.set(key, row);
  }

  for (let index = 0; index < identityRows.sources.length; index += 1) {
    const row = identityRows.sources[index];
    const current = sourceById.get(row.id);
    if (current) {
      if (!compareSame(current, [["name"], ["origin"]], row)) refusedProblems.push(`identity.sources[${index}]: '${row.id}' exists with different content`);
      continue;
    }
    toInsert.sources.push(row);
    registerEntity(row.id, "source");
    sourceById.set(row.id, row);
  }

  for (const [id, type] of pendingEntities.entries()) entityTypeById.set(id, type);

  const assertionRefs = new Set();
  for (let index = 0; index < assertions.length; index += 1) {
    const row = assertions[index];
    if (row.ref === "") refusedProblems.push(`assertions[${index}].ref: must not be empty`);
    if (assertionRefs.has(row.ref)) refusedProblems.push(`assertions[${index}].ref: duplicate ref '${row.ref}' in request`);
    assertionRefs.add(row.ref);
    if (!entityTypeById.has(row.entity)) refusedProblems.push(`assertions[${index}].entity: no entity '${row.entity}'`);
    if (!kindById.has(row.kind)) refusedProblems.push(`assertions[${index}].kind: no kind '${row.kind}'`);
    if (role.assertionKinds && !role.assertionKinds.has(row.kind)) {
      return json(403, { error: "forbidden", problem: `${roleName} token may not write assertions of kind '${row.kind}'` });
    }
    const kind = kindById.get(row.kind);
    const entityType = entityTypeById.get(row.entity);
    if (kind) {
      const entityTypes = JSON.parse(kind.entity_types);
      if (!entityTypes.includes(entityType)) refusedProblems.push(`assertions[${index}]: kind '${row.kind}' does not apply to entity '${row.entity}'`);
      const allowedValues = kind.allowed_values ? JSON.parse(kind.allowed_values) : null;
      if (kind.value_type === "text" && typeof row.value !== "string") refusedProblems.push(`assertions[${index}].value: expected text`);
      if (kind.value_type === "number" && !(typeof row.value === "number" && Number.isFinite(row.value))) refusedProblems.push(`assertions[${index}].value: expected a finite number`);
      if (allowedValues && !allowedValues.includes(row.value)) refusedProblems.push(`assertions[${index}].value: ${JSON.stringify(row.value)} is not allowed for kind '${row.kind}'`);
    }
    if (!sourceById.has(row.source)) refusedProblems.push(`assertions[${index}].source: no source '${row.source}'`);
    checkTime(`assertions[${index}].valid_from`, row.valid_from, nowMs, refusedProblems);
    if (row.valid_to != null) {
      checkTime(`assertions[${index}].valid_to`, row.valid_to, nowMs, refusedProblems);
      if (typeof row.valid_from === "string" && typeof row.valid_to === "string" && row.valid_to <= row.valid_from) {
        refusedProblems.push(`assertions[${index}].valid_to: must be after valid_from`);
      }
    }
    checkTime(`assertions[${index}].observed_at`, row.observed_at, nowMs, refusedProblems);
    if (!BASIS_VALUES.has(row.basis)) refusedProblems.push(`assertions[${index}].basis: must be one of ${[...BASIS_VALUES].join(", ")}`);
    if (row.basis === "projected" && (typeof row.method !== "string" || !row.method.trim())) refusedProblems.push(`assertions[${index}].method: required when basis is projected`);
    if (typeof row.evidence !== "string" || row.evidence.length < 1) refusedProblems.push(`assertions[${index}].evidence: must be non-empty`);
    if (row.evidence_sha256 != null && (typeof row.evidence_sha256 !== "string" || !HEX64_RE.test(row.evidence_sha256))) {
      refusedProblems.push(`assertions[${index}].evidence_sha256: must be 64 lowercase hex`);
    }
    toInsert.assertions.push(row);
  }

  const decisionRefs = new Set();
  const seenDecisionKeys = new Set();
  const supersedesConflicts = [];
  for (let index = 0; index < decisions.length; index += 1) {
    const row = decisions[index];
    if (row.ref === "") refusedProblems.push(`decisions[${index}].ref: must not be empty`);
    if (decisionRefs.has(row.ref)) refusedProblems.push(`decisions[${index}].ref: duplicate ref '${row.ref}' in request`);
    decisionRefs.add(row.ref);
    if (!entityTypeById.has(row.entity)) refusedProblems.push(`decisions[${index}].entity: no entity '${row.entity}'`);
    if (!kindById.has(row.kind)) refusedProblems.push(`decisions[${index}].kind: no kind '${row.kind}'`);
    const key = entityKey(row.entity, row.kind);
    if (seenDecisionKeys.has(key)) refusedProblems.push(`decisions[${index}]: duplicate decision for entity '${row.entity}' and kind '${row.kind}'`);
    seenDecisionKeys.add(key);
    const decisionKind = kindById.get(row.kind);
    if (decisionKind) {
      if (!JSON.parse(decisionKind.entity_types).includes(entityTypeById.get(row.entity))) {
        refusedProblems.push(`decisions[${index}]: kind '${row.kind}' does not apply to entity '${row.entity}'`);
      }
      if (decisionKind.value_type === "text" && typeof row.value !== "string") refusedProblems.push(`decisions[${index}].value: expected text`);
      if (decisionKind.value_type === "number" && !(typeof row.value === "number" && Number.isFinite(row.value))) refusedProblems.push(`decisions[${index}].value: expected a finite number`);
      const allowed = decisionKind.allowed_values ? JSON.parse(decisionKind.allowed_values) : null;
      if (allowed && !allowed.includes(row.value) && !(row.kind === "risk" && row.value === "unknown")) refusedProblems.push(`decisions[${index}].value: ${JSON.stringify(row.value)} is not allowed for kind '${row.kind}'`);
    }
    checkTime(`decisions[${index}].valid_from`, row.valid_from, nowMs, refusedProblems);
    if (typeof row.rule !== "string" || !row.rule.trim()) refusedProblems.push(`decisions[${index}].rule: must be non-empty`);
    if (typeof row.rule_version !== "string" || !row.rule_version.trim()) refusedProblems.push(`decisions[${index}].rule_version: must be non-empty`);

    const inputs = row.inputs;
    let winnerCount = 0;
    let winnerValue;
    const inputAssertions = new Set();
    for (let inputIndex = 0; inputIndex < inputs.length; inputIndex += 1) {
      const input = inputs[inputIndex];
      if (inputAssertions.has(input.assertion)) refusedProblems.push(`decisions[${index}].inputs[${inputIndex}].assertion: '${input.assertion}' is listed twice`);
      inputAssertions.add(input.assertion);
      if (!DECISION_INPUT_ROLES.has(input.role)) refusedProblems.push(`decisions[${index}].inputs[${inputIndex}].role: invalid role '${input.role}'`);
      if (typeof input.why !== "string" || !input.why.trim()) refusedProblems.push(`decisions[${index}].inputs[${inputIndex}].why: must be non-empty`);
      const assertion = assertionById.get(input.assertion);
      if (!assertion) {
        refusedProblems.push(`decisions[${index}].inputs[${inputIndex}].assertion: no assertion '${input.assertion}'`);
        continue;
      }
      if (retractedAssertionIds.has(input.assertion)) refusedProblems.push(`decisions[${index}].inputs[${inputIndex}].assertion: assertion '${input.assertion}' is retracted`);
      if (assertion.entity_id !== row.entity || assertion.kind !== row.kind) {
        refusedProblems.push(`decisions[${index}].inputs[${inputIndex}]: assertion '${input.assertion}' is not about ${row.entity}/${row.kind}`);
      }
      if (input.role === "won") {
        winnerCount += 1;
        winnerValue = assertion.value;
      }
      toInsert.decisionInputs.push({ decisionRef: row.ref, assertion: input.assertion, role: input.role, why: input.why });
    }

    const winnerInput = inputs.find((input) => input?.role === "won");
    const winnerOrigin = sourceById.get(assertionById.get(winnerInput?.assertion)?.source_id)?.origin;
    for (let inputIndex = 0; inputIndex < inputs.length; inputIndex += 1) {
      const input = inputs[inputIndex];
      if (winnerOrigin === undefined || !["confirms", "contradicts"].includes(input?.role)) continue;
      const origin = sourceById.get(assertionById.get(input.assertion)?.source_id)?.origin;
      if (origin === winnerOrigin) refusedProblems.push(`decisions[${index}].inputs[${inputIndex}]: '${input.role}' must come from another origin than the winner's ('${origin}')`);
    }
    if (row.value === "unknown") {
      if (winnerCount !== 0) refusedProblems.push(`decisions[${index}]: unknown decision must not have a winner input`);
    } else {
      if (winnerCount !== 1) refusedProblems.push(`decisions[${index}]: exactly one input must be role 'won'`);
      const comparable = (value) => typeof value === "string" || (typeof value === "number" && Number.isFinite(value));
      if (winnerCount === 1 && comparable(row.value) && String(winnerValue) !== String(row.value)) {
        refusedProblems.push(`decisions[${index}]: winner value ${JSON.stringify(String(winnerValue))} does not match decision value ${JSON.stringify(row.value)}`);
      }
    }

    const current = currentDecisionByKey.get(key);
    if (current == null) {
      if (row.supersedes !== null) supersedesConflicts.push(`decisions[${index}].supersedes: expected null because there is no current decision`);
    } else if (row.supersedes !== current) {
      supersedesConflicts.push(`decisions[${index}].supersedes: expected current decision id ${current}`);
    }

    toInsert.decisions.push(row);
  }

  const seenRetractions = new Set();
  for (let index = 0; index < retractions.length; index += 1) {
    const row = retractions[index];
    if (typeof row.reason !== "string" || !row.reason.trim()) refusedProblems.push(`retractions[${index}].reason: must be non-empty`);
    if (typeof row.by !== "string" || !row.by.trim()) refusedProblems.push(`retractions[${index}].by: must be non-empty`);
    if (!assertionById.has(row.assertion)) refusedProblems.push(`retractions[${index}].assertion: no assertion '${row.assertion}'`);
    if (retractedAssertionIds.has(row.assertion)) refusedProblems.push(`retractions[${index}].assertion: assertion '${row.assertion}' is already retracted`);
    if (seenRetractions.has(row.assertion)) refusedProblems.push(`retractions[${index}].assertion: duplicate retraction for assertion '${row.assertion}'`);
    seenRetractions.add(row.assertion);
    toInsert.retractions.push(row);
  }

  if (supersedesConflicts.length || refusedProblems.length) {
    // An identical request may have committed since our first look: its receipt, not a refusal built on its rows.
    const again = await replayIfExists(env, payload.idempotency_key, requestSha256, role.engine);
    if (again) return again;
  }
  if (supersedesConflicts.length) return json(409, { error: "conflict", problem: supersedesConflicts[0] });

  // Only when this request adds PRN rows, and only over the PRNs it names: a new row can only shorten its own
  // satellite's earlier period, so no other PRN can start overlapping. (The database checks the whole table too.)
  const touched = new Set(toInsert.identifiers.filter((row) => row.scheme === "PRN" && row.value != null).map((row) => row.value));
  const prnPeriods = touched.size
    ? buildPeriods([...existing.identifierRows, ...toInsert.identifiers]).filter((period) => touched.has(period.value))
    : [];
  for (let i = 0; i < prnPeriods.length; i += 1) {
    for (let j = i + 1; j < prnPeriods.length; j += 1) {
      const left = prnPeriods[i];
      const right = prnPeriods[j];
      if (left.value !== right.value || left.svn === right.svn) continue;
      if (overlaps(left.start, left.end, right.start, right.end)) {
        refusedProblems.push(`identity.identifiers: PRN '${left.value}' overlaps for satellites '${left.svn}' and '${right.svn}'`);
      }
    }
  }

  if (refusedProblems.length) return json(422, { error: "refused", problems: refusedProblems });

  const rowsWritten =
    toInsert.entities.length +
    toInsert.constellations.length +
    toInsert.planes.length +
    toInsert.slots.length +
    toInsert.blocks.length +
    toInsert.launches.length +
    toInsert.satellites.length +
    toInsert.identifiers.length +
    toInsert.slotPeriods.length +
    toInsert.sources.length +
    toInsert.assertions.length +
    toInsert.retractions.length +
    toInsert.decisions.length +
    toInsert.decisionInputs.length +
    readings.length;

  // The cap counts rows written, entity rows included (each new constellation, plane, slot, satellite or source
  // writes two), not only the rows sent.
  if (rowsWritten > MAX_ROWS) return json(413, { error: "too_large", problem: `this request would write ${rowsWritten} rows; at most ${MAX_ROWS}` });

  const insertBatch = [
    env.DB.prepare(
      "INSERT INTO run (engine, job, code_version, started_at, finished_at, result, idempotency_key, request_sha256, rows_written, recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
    ).bind(role.engine, payload.run.job, payload.run.code_version, payload.run.started_at, payload.run.finished_at, payload.run.result, payload.idempotency_key, requestSha256, rowsWritten, now),
  ];

  for (const row of toInsert.entities) {
    insertBatch.push(env.DB.prepare("INSERT INTO entity (id, type, run_id) VALUES (?, ?, (SELECT id FROM run WHERE idempotency_key = ?))").bind(row.id, row.type, payload.idempotency_key));
  }
  for (const row of toInsert.constellations) {
    insertBatch.push(env.DB.prepare("INSERT INTO constellation (id, name, run_id) VALUES (?, ?, (SELECT id FROM run WHERE idempotency_key = ?))").bind(row.id, row.name, payload.idempotency_key));
  }
  for (const row of toInsert.planes) {
    insertBatch.push(
      env.DB.prepare("INSERT INTO plane (id, constellation, name, orbit_class, inclination_deg, node_deg, run_id) VALUES (?, ?, ?, ?, ?, ?, (SELECT id FROM run WHERE idempotency_key = ?))")
        .bind(row.id, row.constellation, row.name, row.orbit_class ?? null, row.inclination_deg ?? null, row.node_deg ?? null, payload.idempotency_key)
    );
  }
  for (const row of toInsert.slots) {
    insertBatch.push(
      env.DB.prepare("INSERT INTO slot (id, plane, name, longitude_deg, run_id) VALUES (?, ?, ?, ?, (SELECT id FROM run WHERE idempotency_key = ?))")
        .bind(row.id, row.plane, row.name, row.longitude_deg ?? null, payload.idempotency_key)
    );
  }
  for (const row of toInsert.blocks) {
    insertBatch.push(env.DB.prepare("INSERT INTO block (id, constellation, run_id) VALUES (?, ?, (SELECT id FROM run WHERE idempotency_key = ?))").bind(row.id, row.constellation, payload.idempotency_key));
  }
  for (const row of toInsert.launches) {
    insertBatch.push(env.DB.prepare("INSERT INTO launch (id, launched_on, run_id) VALUES (?, ?, (SELECT id FROM run WHERE idempotency_key = ?))").bind(row.id, row.launched_on ?? null, payload.idempotency_key));
  }
  for (const row of toInsert.satellites) {
    insertBatch.push(
      env.DB.prepare("INSERT INTO satellite (svn, constellation, block, launch, name, run_id) VALUES (?, ?, ?, ?, ?, (SELECT id FROM run WHERE idempotency_key = ?))")
        .bind(row.svn, row.constellation, row.block, row.launch ?? null, row.name ?? null, payload.idempotency_key)
    );
  }
  for (const row of toInsert.identifiers) {
    insertBatch.push(
      env.DB.prepare("INSERT INTO satellite_identifier (svn, scheme, value, valid_from, run_id) VALUES (?, ?, ?, ?, (SELECT id FROM run WHERE idempotency_key = ?))")
        .bind(row.svn, row.scheme, row.value ?? null, row.valid_from ?? null, payload.idempotency_key)
    );
  }
  for (const row of toInsert.slotPeriods) {
    insertBatch.push(
      env.DB.prepare("INSERT INTO slot_period (svn, slot, valid_from, run_id) VALUES (?, ?, ?, (SELECT id FROM run WHERE idempotency_key = ?))")
        .bind(row.svn, row.slot ?? null, row.valid_from, payload.idempotency_key)
    );
  }
  for (const row of toInsert.sources) {
    insertBatch.push(
      env.DB.prepare("INSERT INTO source (id, name, origin, run_id) VALUES (?, ?, ?, (SELECT id FROM run WHERE idempotency_key = ?))")
        .bind(row.id, row.name, row.origin, payload.idempotency_key)
    );
  }
  for (const row of toInsert.assertions) {
    insertBatch.push(
      env.DB.prepare(
        "INSERT INTO assertion (run_id, ref, entity_id, kind, value, valid_from, valid_to, observed_at, basis, method, source_id, evidence, evidence_sha256, written_by, recorded_at) " +
        "VALUES ((SELECT id FROM run WHERE idempotency_key = ?), ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
      ).bind(
        payload.idempotency_key,
        row.ref,
        row.entity,
        row.kind,
        String(row.value),
        row.valid_from,
        row.valid_to ?? null,
        row.observed_at,
        row.basis,
        row.method ?? null,
        row.source,
        row.evidence,
        row.evidence_sha256 ?? null,
        role.engine,
        now
      )
    );
  }
  for (const row of toInsert.retractions) {
    insertBatch.push(
      env.DB.prepare(
        "INSERT INTO retraction (assertion_id, reason, by, pr_url, run_id, recorded_at) VALUES (?, ?, ?, ?, (SELECT id FROM run WHERE idempotency_key = ?), ?)"
      ).bind(row.assertion, row.reason, row.by, row.pr_url ?? null, payload.idempotency_key, now)
    );
  }
  for (const row of toInsert.decisions) {
    insertBatch.push(
      env.DB.prepare(
        "INSERT INTO decision (run_id, ref, entity_id, kind, value, valid_from, decided_at, rule, rule_version, supersedes, written_by) " +
        "VALUES ((SELECT id FROM run WHERE idempotency_key = ?), ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
      ).bind(payload.idempotency_key, row.ref, row.entity, row.kind, String(row.value), row.valid_from, now, row.rule, row.rule_version, row.supersedes, role.engine)
    );
  }
  for (const row of toInsert.decisionInputs) {
    insertBatch.push(
      env.DB.prepare(
        "INSERT INTO decision_input (decision_id, assertion_id, role, why) VALUES (" +
        "(SELECT id FROM decision WHERE run_id = (SELECT id FROM run WHERE idempotency_key = ?) AND ref = ?), ?, ?, ?)"
      ).bind(payload.idempotency_key, row.decisionRef, row.assertion, row.role, row.why)
    );
  }

  insertBatch.push(...readingInserts(env, readings, payload.idempotency_key));
  if (toInsert.identifiers.length) insertBatch.push(env.DB.prepare("INSERT INTO prn_check VALUES (NULL)"));

  await env.DB.batch(insertBatch);   // a refusal or a failure here is classified in handleWrite

  const runRow = await env.DB.prepare("SELECT id, rows_written FROM run WHERE idempotency_key = ?").bind(payload.idempotency_key).first();
  const pointer = await publishing(publishSnapshot(env));
  const receipt = await buildReceipt(env, runRow, false, pointer);
  return json(200, receipt);
}
