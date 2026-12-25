// Integration tests for the Almanac Worker using Miniflare + real D1/R2 bindings.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { Miniflare } from "miniflare";
import { classify, handleWrite } from "./write.js";
import { buildSnapshot, publishSnapshot } from "./snapshot.js";
import { resolveRole } from "./worker.js";

const scriptPath = new URL("./worker.js", import.meta.url).pathname;
const migrationSql = readFileSync(new URL("./migrations/0001_core.sql", import.meta.url), "utf8");
const allMigrations = ["0001_core", "0002_risk", "0003_declared_use", "0004_score"]
  .map((name) => readFileSync(new URL(`./migrations/${name}.sql`, import.meta.url), "utf8")).join("\n");
const migrationStatements = (() => {
  const cleanedLines = allMigrations.split("\n").map((line) => line.replace(/--.*$/, "").trim());
  const statements = [];
  let current = "";
  let inTrigger = false;

  for (const line of cleanedLines) {
    if (!line) continue;
    if (!inTrigger && /^CREATE TRIGGER /i.test(line)) inTrigger = true;
    current = current ? `${current} ${line}` : line;
    if (!line.endsWith(";")) continue;
    if (inTrigger && !/END;$/i.test(line)) continue;
    statements.push(current.slice(0, -1).replace(/\s+/g, " ").trim());
    current = "";
    inTrigger = false;
  }

  if (current.trim()) statements.push(current.replace(/\s+/g, " ").trim());
  return statements;
})();

const TOKENS = {
  status: "token-status",
  risk: "token-risk",
  registry: "token-registry",
  decider: "token-decider",
  export: "token-export",
};

const commonIdentity = {
  constellations: [{ id: "E", name: "Galileo" }],
  planes: [{ id: "E/2", constellation: "E", name: "2", orbit_class: "MEO" }],
  slots: [{ id: "E/2/B05", plane: "E/2", name: "B05" }],
  blocks: [{ id: "GAL-2", constellation: "E" }],
  launches: [{ id: "2016-030" }, { id: "2014-050" }],
  satellites: [
    { svn: "E201", constellation: "E", block: "GAL-2", launch: "2014-050", name: "GSAT0201" },
    { svn: "E210", constellation: "E", block: "GAL-2", launch: "2016-030", name: "GSAT0210" },
  ],
  identifiers: [
    { svn: "E201", scheme: "PRN", value: "E18", valid_from: "2014-08-22T00:00:00Z" },
    { svn: "E201", scheme: "NORAD", value: "40128", valid_from: null },
    { svn: "E201", scheme: "COSPAR", value: "2014-050A", valid_from: null },
    { svn: "E210", scheme: "PRN", value: "E01", valid_from: "2016-05-24T00:00:00Z" },
    { svn: "E210", scheme: "NORAD", value: "41550", valid_from: null },
    { svn: "E210", scheme: "COSPAR", value: "2016-030B", valid_from: null },
  ],
  slot_periods: [{ svn: "E210", slot: "E/2/B05", valid_from: "2026-12-16T06:00:00Z" }],
  sources: [{ id: "broadcast-health", name: "Broadcast health flag (BKG daily navigation file)", origin: "operator:galileo" }],
};

const iso = (deltaMs = -60_000) => new Date(Date.now() + deltaMs).toISOString().slice(0, 19) + "Z";
const run = (result = "ok") => ({ job: "almanac-job", code_version: "23209ef", started_at: iso(-90_000), finished_at: iso(-30_000), result });

async function createHarness({ limit = 60 } = {}) {
  const mf = new Miniflare({
    modules: true,
    scriptPath,
    modulesRoot: new URL(".", import.meta.url).pathname,
    modulesRules: [{ type: "ESModule", include: ["**/*.js"] }],
    compatibilityDate: "2026-10-01",
    d1Databases: { DB: "almanac-test" },
    r2Buckets: { SNAPSHOTS: "almanac-snapshots-test" },
    ratelimits: { PUBLIC_READS: { simple: { limit, period: 60 } } },
    bindings: {
      TOKEN_STATUS: TOKENS.status,
      TOKEN_RISK: TOKENS.risk,
      TOKEN_REGISTRY: TOKENS.registry,
      TOKEN_DECIDER: TOKENS.decider,
      TOKEN_EXPORT: TOKENS.export,
    },
  });
  const db = await mf.getD1Database("DB");
  for (const statement of migrationStatements) await db.exec(statement);
  const bucket = await mf.getR2Bucket("SNAPSHOTS");
  return { mf, db, bucket };
}

async function req(harness, path, { method = "GET", token, body, headers = {} } = {}) {
  const nextHeaders = new Headers(headers);
  if (token) nextHeaders.set("Authorization", `Bearer ${token}`);
  let payload = body;
  if (body && typeof body === "object" && !(body instanceof ArrayBuffer)) {
    payload = JSON.stringify(body);
    nextHeaders.set("Content-Type", "application/json");
  }
  return harness.mf.dispatchFetch(`https://almanac.opengnss.org${path}`, { method, headers: nextHeaders, body: payload });
}

const json = (response) => response.json();

async function seedIdentity(harness, idempotencyKey = "registry:seed") {
  const response = await req(harness, "/v1/write", {
    method: "POST",
    token: TOKENS.registry,
    body: { idempotency_key: idempotencyKey, run: run(), identity: commonIdentity },
  });
  assert.equal(response.status, 200);
  return json(response);
}

async function writeStatusAssertion(harness, idempotencyKey = "status:a1", overrides = {}) {
  const assertion = {
    ref: "E210/operating_status/broadcast-health",
    entity: "E210",
    kind: "operating_status",
    value: "not usable",
    valid_from: "2026-12-16T00:00:00Z",
    valid_to: null,
    observed_at: "2026-12-16T06:00:00Z",
    basis: "reported",
    method: null,
    source: "broadcast-health",
    evidence: "orbit-checks:orbit_gap.json day=2026-12-16 satellite=GSAT0210 health=unhealthy",
    evidence_sha256: "41c0b5ab1f4db6ef90157f0f9dc8db5d0a4bc63a942f925ac5096a66f68e7ae1",
    ...overrides,
  };
  const response = await req(harness, "/v1/write", {
    method: "POST",
    token: TOKENS.status,
    body: { idempotency_key: idempotencyKey, run: run(), assertions: [assertion] },
  });
  return { response, payload: await json(response) };
}

async function writeDecision(harness, { idempotencyKey, assertionId, supersedes, value = "not usable", inputs, ref = "E210/operating_status" }) {
  const decisionInputs = inputs ?? [{ assertion: assertionId, role: "won", why: "the operator's own broadcast flag" }];
  const response = await req(harness, "/v1/write", {
    method: "POST",
    token: TOKENS.decider,
    body: {
      idempotency_key: idempotencyKey,
      run: run(),
      decisions: [{
        ref,
        entity: "E210",
        kind: "operating_status",
        value,
        valid_from: "2026-12-16T00:00:00Z",
        rule: "rule_3_broadcast_health",
        rule_version: "1",
        supersedes,
        inputs: decisionInputs,
      }],
    },
  });
  return { response, payload: await json(response) };
}

test("401 when /v1/write has no token", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  const response = await req(h, "/v1/write", { method: "POST", body: {} });
  assert.equal(response.status, 401);
  assert.match((await json(response)).problem, /invalid bearer token/i);
});

test("403 when token role writes a forbidden section", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  const response = await req(h, "/v1/write", {
    method: "POST",
    token: TOKENS.status,
    body: { idempotency_key: "status:forbidden", run: run(), decisions: [] },
  });
  assert.equal(response.status, 403);
  assert.match((await json(response)).problem, /may not write section 'decisions'/);
});

test("400 when body is not JSON", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  const response = await req(h, "/v1/write", {
    method: "POST",
    token: TOKENS.registry,
    body: "{not-json",
    headers: { "Content-Type": "application/json" },
  });
  assert.equal(response.status, 400);
  assert.match((await json(response)).problem, /not valid JSON/i);
});

test("413 when request has more than 5000 rows", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  const assertions = [];
  for (let i = 0; i < 5001; i += 1) {
    assertions.push({
      ref: `E210/operating_status/broadcast-health/${i}`,
      entity: "E210",
      kind: "operating_status",
      value: "not usable",
      valid_from: "2026-12-16T00:00:00Z",
      observed_at: "2026-12-16T06:00:00Z",
      basis: "reported",
      source: "broadcast-health",
      evidence: "evidence",
    });
  }
  const response = await req(h, "/v1/write", {
    method: "POST",
    token: TOKENS.status,
    body: { idempotency_key: "status:many", run: run(), assertions },
  });
  assert.equal(response.status, 413);
  assert.match((await json(response)).problem, /5000 rows/i);
});

test("422 lists refusal problems", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h);
  const { response, payload } = await writeStatusAssertion(h, "status:bad", { entity: "E299", basis: "invalid", evidence_sha256: "bad" });
  assert.equal(response.status, 422);
  assert.equal(payload.error, "refused");
  assert.ok(payload.problems.some((problem) => /no entity 'E299'/.test(problem)));
  assert.ok(payload.problems.some((problem) => /basis/.test(problem)));
});

test("identity replay as a new run skips unchanged rows and changed rows are refused", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());

  await seedIdentity(h, "registry:initial");
  const unchanged = await req(h, "/v1/write", {
    method: "POST",
    token: TOKENS.registry,
    body: { idempotency_key: "registry:unchanged", run: run(), identity: commonIdentity },
  });
  assert.equal(unchanged.status, 200);
  assert.equal((await json(unchanged)).rows_written, 0);

  const changedIdentity = structuredClone(commonIdentity);
  changedIdentity.sources[0].name = "Changed source name";
  const changed = await req(h, "/v1/write", {
    method: "POST",
    token: TOKENS.registry,
    body: { idempotency_key: "registry:changed", run: run(), identity: changedIdentity },
  });
  assert.equal(changed.status, 422);
  assert.match(JSON.stringify(await json(changed)), /different content/);
});

test("an identity row already held is refused with other content in every section, never skipped as if it were the same", async (t) => {
  const harness = await createHarness();
  t.after(() => harness.mf.dispose());
  await seedIdentity(harness);
  const changed = {
    constellations: { name: "Galileo two" }, planes: { orbit_class: "IGSO" }, slots: { longitude_deg: 12 },
    launches: { launched_on: "2016-05-24T00:00:00Z" }, satellites: { name: "another name" }, identifiers: { value: "E19" },
    slot_periods: { slot: null }, sources: { origin: "igs" },
  };   // a block has nothing else to change: its constellation is the case below
  for (const [section, change] of Object.entries(changed)) {
    const response = await req(harness, "/v1/write", {
      method: "POST", token: TOKENS.registry,
      body: { idempotency_key: `registry:changed-${section}`, run: run(), identity: { [section]: [{ ...commonIdentity[section][0], ...change }] } },
    });
    assert.equal(response.status, 422, section);
    assert.match((await json(response)).problems.join(), /exists with different content/, section);
  }
  const moved = await req(harness, "/v1/write", {
    method: "POST", token: TOKENS.registry,
    body: { idempotency_key: "registry:changed-block", run: run(), identity: { constellations: [{ id: "G", name: "GPS" }], blocks: [{ id: "GAL-2", constellation: "G" }] } },
  });
  assert.equal(moved.status, 422);
});

test("the published snapshot gives each satellite its numbers and slot of now; only the listed tables are exported", async (t) => {
  const harness = await createHarness();
  t.after(() => harness.mf.dispose());
  await seedIdentity(harness);
  const give = (key, value, valid_from) => post(harness, TOKENS.registry, { idempotency_key: key, run: run(), identity: {
    slots: [{ id: "E/2/9", plane: "E/2", name: "9", longitude_deg: null }],
    identifiers: [{ svn: "E210", scheme: "PRN", value, valid_from }], slot_periods: [{ svn: "E210", slot: "E/2/9", valid_from }] } });
  assert.equal((await give("registry:planned", "E41", "2099-01-01T00:00:00Z")).status, 422);   // not its number yet
  assert.equal((await give("registry:learned-late", "E39", "2016-05-01T00:00:00Z")).status, 200);   // an old one, written last
  const pointer = await json(await req(harness, "/v1/snapshot/latest"));
  const { satellites } = await json(await req(harness, `/v1/snapshot/${pointer.key}`));
  assert.deepEqual(satellites.find((row) => row.svn === "E210"), {
    svn: "E210", constellation: "E", block: "GAL-2", launch: "2016-030", name: "GSAT0210",
    prn: "E01", norad: "41550", cospar: "2016-030B", slot: "E/2/B05",
  });
  assert.equal((await req(harness, "/v1/export/sqlite_master?until=1", { token: TOKENS.export })).status, 404);
});

test("PRN overlap is refused", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h);
  const overlap = await req(h, "/v1/write", {
    method: "POST",
    token: TOKENS.registry,
    body: {
      idempotency_key: "registry:overlap",
      run: run(),
      identity: {
        identifiers: [{ svn: "E210", scheme: "PRN", value: "E18", valid_from: "2025-01-01T00:00:00Z" }],
      },
    },
  });
  assert.equal(overlap.status, 422);
  assert.match(JSON.stringify(await json(overlap)), /PRN 'E18' overlaps/);
});

test("decision supersedes checks: wrong refused, right accepted, stale supersedes is 409", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h);
  const assertionWrite = await writeStatusAssertion(h, "status:decision-seed");
  assert.equal(assertionWrite.response.status, 200);
  const assertionId = assertionWrite.payload.assertions["E210/operating_status/broadcast-health"];

  const wrong = await writeDecision(h, { idempotencyKey: "decider:wrong", assertionId, supersedes: 99999 });
  assert.equal(wrong.response.status, 409);
  assert.match(wrong.payload.problem, /supersedes/i);

  const first = await writeDecision(h, { idempotencyKey: "decider:first", assertionId, supersedes: null });
  assert.equal(first.response.status, 200);

  const stale = await writeDecision(h, { idempotencyKey: "decider:stale", assertionId, supersedes: null, ref: "E210/operating_status/second" });
  assert.equal(stale.response.status, 409);
});

test("unknown decision can have no winner; non-unknown without winner is refused", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h);

  const unknown = await req(h, "/v1/write", {
    method: "POST",
    token: TOKENS.decider,
    body: {
      idempotency_key: "decider:unknown-ok",
      run: run(),
      decisions: [{
        ref: "E210/operating_status",
        entity: "E210",
        kind: "operating_status",
        value: "unknown",
        valid_from: "2026-12-16T00:00:00Z",
        rule: "rule_unknown",
        rule_version: "1",
        supersedes: null,
        inputs: [],
      }],
    },
  });
  assert.equal(unknown.status, 200);

  const noWinner = await req(h, "/v1/write", {
    method: "POST",
    token: TOKENS.decider,
    body: {
      idempotency_key: "decider:no-winner",
      run: run(),
      decisions: [{
        ref: "E210/operating_status/no-winner",
        entity: "E210",
        kind: "operating_status",
        value: "not usable",
        valid_from: "2026-12-16T00:00:00Z",
        rule: "rule_no_winner",
        rule_version: "1",
        supersedes: (await json(unknown)).decisions["E210/operating_status"],
        inputs: [],
      }],
    },
  });
  assert.equal(noWinner.status, 422);
  assert.match(JSON.stringify(await json(noWinner)), /exactly one input must be role 'won'/);
});

test("decision input may not use a retracted assertion", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h);
  const assertionWrite = await writeStatusAssertion(h, "status:retract-input");
  const assertionId = assertionWrite.payload.assertions["E210/operating_status/broadcast-health"];

  const retract = await req(h, "/v1/write", {
    method: "POST",
    token: TOKENS.registry,
    body: {
      idempotency_key: "registry:retract",
      run: run(),
      retractions: [{ assertion: assertionId, reason: "wrong satellite in the file", by: "github:login", pr_url: "https://github.com/Open-GNSS/GNSS-Constellation-Health-Monitoring-System/pull/360" }],
    },
  });
  assert.equal(retract.status, 200);

  const decision = await writeDecision(h, { idempotencyKey: "decider:retracted", assertionId, supersedes: null });
  assert.equal(decision.response.status, 422);
  assert.match(JSON.stringify(decision.payload), /is retracted/);
});

test("same bytes with same idempotency key replays original receipt, different bytes returns 409", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h);
  const payload = {
    idempotency_key: "status:replay",
    run: run(),
    assertions: [{
      ref: "E210/operating_status/broadcast-health",
      entity: "E210",
      kind: "operating_status",
      value: "not usable",
      valid_from: "2026-12-16T00:00:00Z",
      valid_to: null,
      observed_at: "2026-12-16T06:00:00Z",
      basis: "reported",
      method: null,
      source: "broadcast-health",
      evidence: "orbit-checks:orbit_gap.json day=2026-12-16 satellite=GSAT0210 health=unhealthy",
      evidence_sha256: "41c0b5ab1f4db6ef90157f0f9dc8db5d0a4bc63a942f925ac5096a66f68e7ae1",
    }],
  };

  const first = await req(h, "/v1/write", { method: "POST", token: TOKENS.status, body: payload });
  const firstJson = await json(first);
  assert.equal(first.status, 200);
  assert.equal(firstJson.replayed, false);

  const second = await req(h, "/v1/write", { method: "POST", token: TOKENS.status, body: payload });
  const secondJson = await json(second);
  assert.equal(second.status, 200);
  assert.equal(secondJson.replayed, true);
  assert.equal(secondJson.run_id, firstJson.run_id);
  assert.deepEqual(secondJson.assertions, firstJson.assertions);
  assert.deepEqual(secondJson.decisions, firstJson.decisions);

  const changed = structuredClone(payload);
  changed.run.code_version = "changed-version";
  const conflict = await req(h, "/v1/write", { method: "POST", token: TOKENS.status, body: changed });
  assert.equal(conflict.status, 409);
  assert.match((await json(conflict)).problem, /different content/);
});

test("snapshot latest pointer moves forward and object sha256 matches", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());

  await seedIdentity(h, "registry:snapshot-1");
  const latest1 = await req(h, "/v1/snapshot/latest");
  const pointer1 = await json(latest1);

  await writeStatusAssertion(h, "status:snapshot-2");
  const latest2 = await req(h, "/v1/snapshot/latest");
  const pointer2 = await json(latest2);

  assert.ok(pointer2.version > pointer1.version);
  assert.match(pointer2.key, /^snapshots\/[0-9]{10}-[0-9a-f]{64}\.json$/);
  const snapshotResponse = await req(h, `/v1/snapshot/${pointer2.key}`);
  assert.equal(snapshotResponse.status, 200);
  const snapshotBytes = new Uint8Array(await snapshotResponse.arrayBuffer());
  const digest = createHash("sha256").update(snapshotBytes).digest("hex");
  assert.equal(digest, pointer2.sha256);
});

test("snapshot publish failure returns 503, retry with same key returns replay receipt", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());

  let failOnce = true;
  const fakeBucket = {
    get: (...args) => h.bucket.get(...args),
    put: async (...args) => {
      if (failOnce && String(args[0]).startsWith("snapshots/")) {
        failOnce = false;
        throw new Error("forced snapshot publish failure");
      }
      return h.bucket.put(...args);
    },
  };

  const payload = { idempotency_key: "registry:503", run: run(), identity: commonIdentity };
  const request = new Request("https://almanac.opengnss.org/v1/write", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const env = { DB: h.db, SNAPSHOTS: fakeBucket };
  const first = await handleWrite(request.clone(), env, "registry");
  assert.equal(first.status, 503);
  assert.equal(first.headers.get("Retry-After"), "5");

  const second = await handleWrite(request.clone(), env, "registry");
  assert.equal(second.status, 200);
  assert.equal((await second.json()).replayed, true);
});

test("D1 append-only triggers reject UPDATE and DELETE", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await assert.rejects(() => h.db.exec("UPDATE run SET job = 'x' WHERE id = 1"), /append-only: run/);
  await assert.rejects(() => h.db.exec("DELETE FROM run WHERE id = 1"), /append-only: run/);
});

test("trace and history expose public decision/input fields and no secrets", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h);
  const assertionWrite = await writeStatusAssertion(h, "status:trace");
  const assertionId = assertionWrite.payload.assertions["E210/operating_status/broadcast-health"];
  await writeDecision(h, { idempotencyKey: "decider:trace", assertionId, supersedes: null });

  const trace = await req(h, "/v1/trace/E210/operating_status", { headers: { "CF-Connecting-IP": "203.0.113.1" } });
  assert.equal(trace.status, 200);
  const traceJson = await json(trace);
  assert.equal(traceJson.inputs[0].role, "won");
  assert.equal(traceJson.inputs[0].source.name, commonIdentity.sources[0].name);
  const traceSerialized = JSON.stringify(traceJson);
  assert.equal(traceSerialized.includes(TOKENS.status), false);
  assert.equal(traceSerialized.includes("request_sha256"), false);
  assert.equal(traceSerialized.includes("idempotency_key"), false);

  const history = await req(h, "/v1/history/E210/operating_status", { headers: { "CF-Connecting-IP": "203.0.113.1" } });
  assert.equal(history.status, 200);
  const historyJson = await json(history);
  assert.ok(historyJson.decisions.length >= 1);
});

test("export endpoint pages in FK-safe tables with next cursor", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());

  // 5,001 runs in one statement: row by row through Miniflare's proxy is slow enough on CI to drop the connection.
  await h.db.prepare(
    "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 5001) " +
    "INSERT INTO run (engine, job, code_version, started_at, finished_at, result, idempotency_key, request_sha256, rows_written, recorded_at) " +
    "SELECT 'registry', 'bulk', 'v1', '2026-01-01T00:00:00Z', '2026-01-01T00:00:01Z', 'ok', 'bulk:' || i, ?, 0, '2026-01-01T00:00:01Z' FROM n"
  ).bind("0".repeat(64)).run();

  const page1 = await req(h, "/v1/export/run?after=0&until=5002", { token: TOKENS.export });
  assert.equal(page1.status, 200);
  const page1Json = await json(page1);
  assert.equal(page1Json.table, "run");
  assert.equal(page1Json.rows.length, 5000);
  assert.ok(page1Json.next !== null);

  const page2 = await req(h, `/v1/export/run?after=${page1Json.next}&until=5002`, { token: TOKENS.export });
  assert.equal(page2.status, 200);
  const page2Json = await json(page2);
  assert.ok(page2Json.rows.length > 0);
  assert.equal(page2Json.next, null);
});

test("rate-limited public reads return 429", async (t) => {
  const h = await createHarness({ limit: 2 });
  t.after(() => h.mf.dispose());
  await seedIdentity(h);
  const assertionWrite = await writeStatusAssertion(h, "status:rate");
  const assertionId = assertionWrite.payload.assertions["E210/operating_status/broadcast-health"];
  await writeDecision(h, { idempotencyKey: "decider:rate", assertionId, supersedes: null });

  const headers = { "CF-Connecting-IP": "203.0.113.99" };
  const a = await req(h, "/v1/trace/E210/operating_status?try=1", { headers });
  const b = await req(h, "/v1/trace/E210/operating_status?try=2", { headers });
  const c = await req(h, "/v1/trace/E210/operating_status?try=3", { headers });
  assert.equal(a.status, 200);
  assert.equal(b.status, 200);
  assert.equal(c.status, 429);
});

test("D1 refuses a second current decision with the message write.js maps to 409", async (t) => {
  // Two deciders that both pass the supersedes check race to the batch; the database stops the second. write.js
  // recognises the refusal by SQLite's message, so pin that message here.
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:race");
  const insert = (ref) => h.db.prepare(
    "INSERT INTO decision (run_id, ref, entity_id, kind, value, valid_from, decided_at, rule, rule_version, supersedes, written_by) " +
    "VALUES (1, ?, 'E210', 'operating_status', 'unknown', '2026-12-16T00:00:00Z', '2026-12-16T00:00:00Z', 'rule_6_unknown', '1', NULL, 'decider')"
  ).bind(ref).run();
  await insert("first");
  await assert.rejects(() => insert("second"), /decision race: a first decision exists/);
});

test("a slower first publish never moves a newer pointer back (create-only latest.json)", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:pointer");
  await h.bucket.put("latest.json", JSON.stringify({ schema: "almanac-snapshot/1", version: 999, sha256: "x", key: "k" }));
  let hidden = true;   // this publisher read "no pointer yet" just before another one created it
  const bucket = {
    get: async (key) => (key === "latest.json" && hidden ? ((hidden = false), null) : h.bucket.get(key)),
    put: (...args) => h.bucket.put(...args),
  };
  const pointer = await publishSnapshot({ DB: h.db, SNAPSHOTS: bucket });
  assert.equal(pointer.version, 999);
  assert.equal(JSON.parse(await (await h.bucket.get("latest.json")).text()).version, 999);
});

test("a PRN freed by a null period may go to another satellite; a held one may not", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:prn-base");
  const identity = (identifiers) => ({ ...commonIdentity, identifiers: [...commonIdentity.identifiers, ...identifiers] });
  const freed = await req(h, "/v1/write", { method: "POST", token: TOKENS.registry, body: {
    idempotency_key: "registry:prn-freed", run: run(),
    identity: identity([{ svn: "E201", scheme: "PRN", value: null, valid_from: "2020-01-01T00:00:00Z" },
                        { svn: "E210", scheme: "PRN", value: "E18", valid_from: "2021-01-01T00:00:00Z" }]) } });
  assert.equal(freed.status, 200, JSON.stringify(await freed.clone().json()));
  const held = await req(h, "/v1/write", { method: "POST", token: TOKENS.registry, body: {
    idempotency_key: "registry:prn-held", run: run(),
    identity: identity([{ svn: "E210", scheme: "PRN", value: "E18", valid_from: "2019-01-01T00:00:00Z" }]) } });
  assert.equal(held.status, 422);
  assert.match(JSON.stringify(await held.json()), /PRN 'E18' overlaps/);
});

test("a decision is checked against its kind, and a failed run carries no rows", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:kind");
  const onSource = await req(h, "/v1/write", { method: "POST", token: TOKENS.decider, body: {
    idempotency_key: "decider:on-source", run: run(),
    decisions: [{ ref: "d", entity: "broadcast-health", kind: "operating_status", value: "unknown",
                  valid_from: "2026-12-16T00:00:00Z", rule: "rule_6_unknown", rule_version: "1", supersedes: null, inputs: [] }] } });
  assert.equal(onSource.status, 422);
  assert.match(JSON.stringify(await onSource.json()), /does not apply to entity 'broadcast-health'/);
  const { response } = await writeStatusAssertion(h, "status:failed-with-rows");
  assert.equal(response.status, 200);
  const failed = await req(h, "/v1/write", { method: "POST", token: TOKENS.status, body: {
    idempotency_key: "status:failed", run: run("failed"),
    assertions: [{ ref: "x", entity: "E201", kind: "operating_status", value: "in service", valid_from: "2026-12-16T00:00:00Z",
                   valid_to: null, observed_at: "2026-12-16T06:00:00Z", basis: "reported", method: null,
                   source: "broadcast-health", evidence: "e", evidence_sha256: null }] } });
  assert.equal(failed.status, 422);
  assert.match(JSON.stringify(await failed.json()), /a failed run carries no rows/);
});

// ---- Round 2 (gpt-6-astra): the schema refuses what the API should never let through, even when a check is skipped.

async function seededDb() {
  const h = await createHarness();
  const run = (sql, ...args) => h.db.prepare(sql).bind(...args).run();
  await run("INSERT INTO entity VALUES ('G', 'constellation', 1), ('E', 'constellation', 1), ('G063', 'satellite', 1), ('G064', 'satellite', 1), ('src', 'source', 1)");
  await run("INSERT INTO constellation (id, name, run_id) VALUES ('G', 'GPS', 1), ('E', 'Galileo', 1)");
  await run("INSERT INTO block VALUES ('GPS-IIF', 'G', 1)");
  await run("INSERT INTO satellite (svn, constellation, block, run_id) VALUES ('G063', 'G', 'GPS-IIF', 1), ('G064', 'G', 'GPS-IIF', 1)");
  await run("INSERT INTO source (id, name, origin, run_id) VALUES ('src', 'A source', 'igs', 1)");
  await run("INSERT INTO assertion (run_id, ref, entity_id, kind, value, valid_from, observed_at, basis, source_id, evidence, written_by, recorded_at) VALUES (1, 'a', 'G063', 'operating_status', 'in service', '2026-12-16T00:00:00Z', '2026-12-16T00:00:00Z', 'reported', 'src', 'e', 'w', '2026-12-16T00:00:00Z')");
  return { h, run };
}

const T = "'2026-12-16T00:00:00Z'";
// One good row per time column, with $ where the time goes: each must refuse every bad value, and NULL where required.
const TIME_COLUMNS = [
  ["run.started_at", true, "INSERT INTO run VALUES (NULL, 'e', 'j', 'v', $, '2026-12-16T00:00:00Z', 'ok', 'k1', '" + "0".repeat(64) + "', 0, " + T + ")"],
  ["run.finished_at", true, "INSERT INTO run VALUES (NULL, 'e', 'j', 'v', '2025-12-15T00:00:00Z', $, 'ok', 'k2', '" + "0".repeat(64) + "', 0, " + T + ")"],
  ["run.recorded_at", true, "INSERT INTO run VALUES (NULL, 'e', 'j', 'v', " + T + ", " + T + ", 'ok', 'k3', '" + "0".repeat(64) + "', 0, $)"],
  ["launch.launched_on", false, "INSERT INTO launch VALUES ('2010-022', $, 1)"],
  ["satellite_identifier.valid_from", false, "INSERT INTO satellite_identifier (svn, scheme, value, valid_from, run_id) VALUES ('G063', 'NORAD', '36585', $, 1)"],
  ["slot_period.valid_from", true, "INSERT INTO slot_period (svn, slot, valid_from, run_id) VALUES ('G063', NULL, $, 1)"],
  ["assertion.valid_from", true, "INSERT INTO assertion (run_id, ref, entity_id, kind, value, valid_from, observed_at, basis, source_id, evidence, written_by, recorded_at) VALUES (1, 'b', 'G063', 'operating_status', 'in service', $, " + T + ", 'reported', 'src', 'e', 'w', " + T + ")"],
  ["assertion.valid_to", false, "INSERT INTO assertion (run_id, ref, entity_id, kind, value, valid_from, valid_to, observed_at, basis, source_id, evidence, written_by, recorded_at) VALUES (1, 'c', 'G063', 'operating_status', 'in service', '2025-01-01T00:00:00Z', $, " + T + ", 'reported', 'src', 'e', 'w', " + T + ")"],
  ["assertion.observed_at", true, "INSERT INTO assertion (run_id, ref, entity_id, kind, value, valid_from, observed_at, basis, source_id, evidence, written_by, recorded_at) VALUES (1, 'd', 'G063', 'operating_status', 'in service', " + T + ", $, 'reported', 'src', 'e', 'w', " + T + ")"],
  ["assertion.recorded_at", true, "INSERT INTO assertion (run_id, ref, entity_id, kind, value, valid_from, observed_at, basis, source_id, evidence, written_by, recorded_at) VALUES (1, 'f', 'G063', 'operating_status', 'in service', " + T + ", " + T + ", 'reported', 'src', 'e', 'w', $)"],
  ["retraction.recorded_at", true, "INSERT INTO retraction (assertion_id, reason, by, run_id, recorded_at) VALUES (1, 'r', 'p', 1, $)"],
  ["decision.valid_from", true, "INSERT INTO decision (run_id, ref, entity_id, kind, value, valid_from, decided_at, rule, rule_version, written_by) VALUES (1, 'x', 'G063', 'operating_status', 'unknown', $, " + T + ", 'r', '1', 'w')"],
  ["decision.decided_at", true, "INSERT INTO decision (run_id, ref, entity_id, kind, value, valid_from, decided_at, rule, rule_version, written_by) VALUES (1, 'y', 'G063', 'lifecycle_phase', 'unknown', " + T + ", $, 'r', '1', 'w')"],
];

test("every time column refuses an unreadable, offset or impossible time, and NULL where a time is required", async (t) => {
  const { h } = await seededDb();
  t.after(() => h.mf.dispose());
  const migrationTimeChecks = (migrationSql.match(/(\w+) IS strftime\('%Y-%m-%dT%H:%M:%SZ', \1, '\+0 seconds'\)/g) ?? []).length;
  assert.equal(TIME_COLUMNS.length, migrationTimeChecks, "a time column was added without a case here");
  for (const [name, required, sql] of TIME_COLUMNS) {
    for (const bad of ["'not-a-time'", "'2026-02-30T00:00:00Z'", "'2026-12-16T24:01:00Z'", "'2026-12-16T00:00:00+00:00'", "'2026-12-16 00:00:00'", ...(required ? ["NULL"] : [])]) {
      await assert.rejects(() => h.db.exec(sql.replace("$", bad)), undefined, `${name} accepted ${bad}`);
    }
    await h.db.exec(sql.replace("$", "'2026-01-01T00:00:00Z'"));   // and a good time is taken
  }
});

test("the schema refuses NULL keys, a stand-in SVN with letters, a block from another constellation, and non-text values", async (t) => {
  const { h, run } = await seededDb();
  t.after(() => h.mf.dispose());
  await assert.rejects(() => run("INSERT INTO entity VALUES (NULL, 'source', 1)"));
  await assert.rejects(() => run("INSERT INTO constellation (id, name, run_id) VALUES (NULL, 'Broken', 1)"));
  await run("INSERT INTO entity VALUES ('I-1abc2', 'satellite', 1), ('E210', 'satellite', 1)");
  await run("INSERT INTO block VALUES ('IRS-1I', 'G', 1)").catch(() => {});
  await assert.rejects(() => run("INSERT INTO satellite (svn, constellation, block, run_id) VALUES ('I-1abc2', 'I', 'GPS-IIF', 1)"));
  await assert.rejects(() => run("INSERT INTO satellite (svn, constellation, block, run_id) VALUES ('E210', 'E', 'GPS-IIF', 1)"), /block must belong/);
  // A number PRN is turned into text by the column's affinity before any CHECK runs: the API refuses it (a later test).
  await run("INSERT INTO entity VALUES ('G/A', 'plane', 1)");
  await run("INSERT INTO plane (id, constellation, name, run_id) VALUES ('G/A', 'G', 'A', 1)");
  await run("INSERT INTO entity VALUES ('G/A/1', 'slot', 1)");
  await assert.rejects(() => run("INSERT INTO slot (id, plane, name, longitude_deg, run_id) VALUES ('G/A/1', 'G/A', '1', 'east', 1)"));
});

test("the database itself stops two satellites holding one PRN, a decision or input about another satellite, and a retracted input, even past the API's checks", async (t) => {
  const { h, run } = await seededDb();
  t.after(() => h.mf.dispose());
  await run("INSERT INTO satellite_identifier (svn, scheme, value, valid_from, run_id) VALUES ('G063', 'PRN', 'G01', '2020-01-01T00:00:00Z', 1)");
  await run("INSERT INTO satellite_identifier (svn, scheme, value, valid_from, run_id) VALUES ('G064', 'PRN', 'G01', '2021-01-01T00:00:00Z', 1)");
  await assert.rejects(() => run("INSERT INTO prn_check VALUES (NULL)"), /PRN overlap/);
  await run("INSERT INTO satellite_identifier (svn, scheme, value, valid_from, run_id) VALUES ('G063', 'PRN', NULL, '2021-01-01T00:00:00Z', 1)");
  await run("INSERT INTO prn_check VALUES (NULL)");   // freed on the day the other took it
  assert.equal((await h.db.prepare("SELECT count(*) AS n FROM prn_check").first()).n, 0);

  const decide = (ref, svn, supersedes) => run("INSERT INTO decision (run_id, ref, entity_id, kind, value, valid_from, decided_at, rule, rule_version, supersedes, written_by) VALUES (1, ?, ?, 'operating_status', 'in service', " + T + ", " + T + ", 'r', '1', ?, 'w')", ref, svn, supersedes);
  await decide("other", "G064", null);
  await assert.rejects(() => decide("wrong", "G063", 1), /same entity and kind/);
  await assert.rejects(() => run("INSERT INTO decision_input VALUES (1, 1, 'won', 'why')"), /about the decision's entity and kind/);

  await run("INSERT INTO retraction (assertion_id, reason, by, run_id, recorded_at) VALUES (1, 'wrong file', 'github:x', 1, " + T + ")");
  await run("INSERT INTO decision (run_id, ref, entity_id, kind, value, valid_from, decided_at, rule, rule_version, written_by) VALUES (1, 'z', 'G063', 'operating_status', 'in service', " + T + ", " + T + ", 'r', '1', 'w')");
  await assert.rejects(() => run("INSERT INTO decision_input VALUES (2, 1, 'won', 'why')"), /retracted/);
});

const post = (h, token, body) => req(h, "/v1/write", { method: "POST", token, body });
const raw = (h, token, text) => h.mf.dispatchFetch("https://almanac.opengnss.org/v1/write",
  { method: "POST", headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" }, body: text });
const withIdentity = (key, patch) => ({ idempotency_key: key, run: run(), identity: { ...commonIdentity, ...patch } });

test("malformed requests are answered 400, never thrown as 500", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  for (const text of ["null", "[]", "7"]) assert.equal((await raw(h, TOKENS.registry, text)).status, 400, text);
  const slot = await post(h, TOKENS.registry, withIdentity("registry:slot7", { slot_periods: [{ svn: "E210", slot: 7, valid_from: "2026-12-16T06:00:00Z" }] }));
  assert.equal(slot.status, 400);
  const noName = await post(h, TOKENS.registry, withIdentity("registry:noname", { constellations: [{ id: "E" }] }));
  assert.equal(noName.status, 400);
  assert.match(JSON.stringify(await noName.json()), /constellations\[0\]\.name: missing field/);
});

test("identity values are typed: a PRN is text, a coordinate a finite number, a PRN period has a start, an SVN its form", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  const cases = [
    [{ identifiers: [{ svn: "E210", scheme: "PRN", value: 18, valid_from: "2016-05-24T00:00:00Z" }] }, /value: must be text or null/],
    [{ identifiers: [{ svn: "E210", scheme: "PRN", value: "E01", valid_from: null }] }, /a PRN period needs its start/],
    [{ identifiers: [{ svn: "E210", scheme: "NORAD", value: null, valid_from: "2026-12-16T00:00:00Z" }] }, /only a PRN period ends with null/],
    [{ slots: [{ id: "E/2/B05", plane: "E/2", name: "B05", longitude_deg: "east" }] }, /longitude_deg: must be a finite number/],
    [{ satellites: [{ svn: "E-1abc2", constellation: "E", block: "GAL-2" }] }, /svn: 'E-1abc2' must be/],
  ];
  for (const [patch, problem] of cases) {
    const response = await post(h, TOKENS.registry, withIdentity(`registry:${JSON.stringify(patch).length}:${problem}`, patch));
    assert.equal(response.status, 400, String(problem));
    assert.match(JSON.stringify(await response.json()), problem);
  }
});

test("an impossible date is refused, not read as the next month", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:feb");
  const { response, payload } = await writeStatusAssertion(h, "status:feb30", { valid_from: "2026-02-30T00:00:00Z" });
  assert.equal(response.status, 422);
  assert.match(JSON.stringify(payload), /valid_from: must be UTC/);
});

test("a row repeated identically in one request is written once; a satellite's block must be its constellation's", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  const twice = await post(h, TOKENS.registry, withIdentity("registry:twice", {
    constellations: [...commonIdentity.constellations, ...commonIdentity.constellations],
    identifiers: [...commonIdentity.identifiers, commonIdentity.identifiers[0]] }));
  assert.equal(twice.status, 200, JSON.stringify(await twice.clone().json()));
  const wrongBlock = await post(h, TOKENS.registry, withIdentity("registry:wrong-block", {
    constellations: [...commonIdentity.constellations, { id: "G", name: "GPS" }],
    blocks: [...commonIdentity.blocks, { id: "GPS-IIF", constellation: "G" }],
    satellites: [...commonIdentity.satellites, { svn: "E211", constellation: "E", block: "GPS-IIF" }] }));
  assert.equal(wrongBlock.status, 422);
  assert.match(JSON.stringify(await wrongBlock.json()), /belongs to another constellation/);
});

test("a replay is authorised like a new write: another token cannot replay a registry batch", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  const body = withIdentity("registry:mine", {});
  assert.equal((await post(h, TOKENS.registry, body)).status, 200);
  assert.equal((await post(h, TOKENS.status, body)).status, 403);
  assert.equal((await post(h, TOKENS.decider, body)).status, 403);
});

test("decision inputs count toward the row limit, and one assertion may be an input once", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:inputs");
  const { payload } = await writeStatusAssertion(h, "status:inputs");
  const id = Object.values(payload.assertions)[0];
  const big = await writeDecision(h, { idempotencyKey: "decider:big", assertionId: id, supersedes: null,
    inputs: Array.from({ length: 5001 }, (_, i) => ({ assertion: id + i, role: i ? "beat" : "won", why: "w" })) });
  assert.equal(big.response?.status ?? big.status, 413);
  const twice = await writeDecision(h, { idempotencyKey: "decider:twice", assertionId: id, supersedes: null,
    inputs: [{ assertion: id, role: "won", why: "w" }, { assertion: id, role: "beat", why: "w" }] });
  const status = twice.response?.status ?? twice.status;
  assert.equal(status, 422);
});

// ---- Round 3 (gpt-6-astra)

test("an identical retry that lost the race to its own first copy gets the receipt, not 409", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:race-replay");
  const body = JSON.stringify({ idempotency_key: "status:race", run: run(), assertions: [{ ref: "a", entity: "E210", kind: "operating_status",
    value: "not usable", valid_from: "2026-12-16T00:00:00Z", valid_to: null, observed_at: "2026-12-16T06:00:00Z", basis: "reported",
    method: null, source: "broadcast-health", evidence: "e", evidence_sha256: null }] });
  const [a, b] = await Promise.all([raw(h, TOKENS.status, body), raw(h, TOKENS.status, body)]);
  assert.deepEqual([a.status, b.status].sort(), [200, 200]);
});

test("field types are checked before binding: objects, numbers for text, and bad UTF-8 are 400", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:types");
  for (const [patch, problem] of [[{ method: {} }, /method: must be text or null/], [{ ref: 1 }, /ref: must be text/],
                                  [{ evidence: ["x"] }, /evidence: must be text/]]) {
    const { response, payload } = await writeStatusAssertion(h, `status:types:${JSON.stringify(patch)}`, patch);
    assert.equal(response.status, 400, JSON.stringify(payload));
    assert.match(JSON.stringify(payload), problem);
  }
  const bad = new Uint8Array([...new TextEncoder().encode('{"idempotency_key":"ké'), 0xff, ...new TextEncoder().encode('","run":{}}')]);
  const response = await h.mf.dispatchFetch("https://almanac.opengnss.org/v1/write",
    { method: "POST", headers: { Authorization: `Bearer ${TOKENS.status}` }, body: bad });
  assert.equal(response.status, 400);
  const plane = await post(h, TOKENS.registry, withIdentity("registry:heo", { planes: [{ id: "E/2", constellation: "E", name: "2", orbit_class: "HEO" }] }));
  assert.equal(plane.status, 400);
});

test("confirms and contradicts must come from another origin than the winner's", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:origin");
  const one = await writeStatusAssertion(h, "status:origin-1");
  const two = await writeStatusAssertion(h, "status:origin-2", { ref: "second", value: "in service" });
  const [won, other] = [Object.values(one.payload.assertions)[0], Object.values(two.payload.assertions)[0]];
  const response = await writeDecision(h, { idempotencyKey: "decider:origin", assertionId: won, supersedes: null,
    inputs: [{ assertion: won, role: "won", why: "w" }, { assertion: other, role: "contradicts", why: "same source" }] });
  const status = response.response?.status ?? response.status;
  assert.equal(status, 422);
});

test("identity added by a racing request between the check and the write asks for the same bytes again (503), and the retry skips it", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  let batches = 0;
  const db = new Proxy(h.db, { get(target, name) {
    if (name !== "batch") return typeof target[name] === "function" ? target[name].bind(target) : target[name];
    return async (statements) => {
      batches += 1;
      if (batches === 2) {   // the first request's write batch (its first batch is the lookup): another request lands first
        await target.batch([target.prepare("INSERT INTO run VALUES (NULL,'registry','j','v','2026-01-01T00:00:00Z','2026-01-01T00:00:00Z','ok','other','" + "0".repeat(64) + "',0,'2026-01-01T00:00:00Z')"),
          target.prepare("INSERT INTO entity VALUES ('E', 'constellation', 2)"), target.prepare("INSERT INTO constellation (id, name, run_id) VALUES ('E', 'Galileo', 2)")]);
      }
      return target.batch(statements);
    };
  } });
  const body = JSON.stringify(withIdentity("registry:raced", {}));
  const call = () => handleWrite(new Request("https://almanac.opengnss.org/v1/write", { method: "POST", body }), { DB: db, SNAPSHOTS: h.bucket }, "registry");
  const first = await call();
  assert.equal(first.status, 503);
  const second = await call();
  assert.equal(second.status, 200, JSON.stringify(await second.clone().json()));
});


// ---- Round 4 (gpt-6-astra, DeepSeek Pro)

const TABLES = ["run", "entity", "constellation", "plane", "slot", "block", "launch", "satellite", "satellite_identifier",
  "slot_period", "source", "kind", "assertion", "retraction", "decision", "decision_input"];

test("a rate-limited read says when to come back", async (t) => {
  const h = await createHarness({ limit: 1 });
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:limit");
  await req(h, "/v1/history/E210/operating_status");
  const limited = await req(h, "/v1/history/E210/operating_status?again");
  assert.equal(limited.status, 429);
  assert.equal(limited.headers.get("Retry-After"), "60");
});

async function everyTableSeeded() {
  const { h, run } = await seededDb();
  await run("INSERT INTO entity VALUES ('G/A', 'plane', 1), ('G/A/1', 'slot', 1)");
  await run("INSERT INTO plane (id, constellation, name, run_id) VALUES ('G/A', 'G', 'A', 1)");
  await run("INSERT INTO slot (id, plane, name, run_id) VALUES ('G/A/1', 'G/A', '1', 1)");
  await run("INSERT INTO launch VALUES ('2010-022', NULL, 1)");
  await run("INSERT INTO satellite_identifier (svn, scheme, value, valid_from, run_id) VALUES ('G063', 'NORAD', '36585', NULL, 1)");
  await run("INSERT INTO slot_period (svn, slot, valid_from, run_id) VALUES ('G063', 'G/A/1', " + T + ", 1)");
  await run("INSERT INTO decision (run_id, ref, entity_id, kind, value, valid_from, decided_at, rule, rule_version, written_by) VALUES (1, 'd', 'G063', 'operating_status', 'in service', " + T + ", " + T + ", 'r', '1', 'w')");
  await run("INSERT INTO decision_input VALUES (1, 1, 'won', 'why')");
  await run("INSERT INTO retraction (assertion_id, reason, by, run_id, recorded_at) VALUES (1, 'r', 'p', 1, " + T + ")");
  return { h, run };
}

test("every table refuses UPDATE, DELETE and an INSERT OR REPLACE that would delete a row, and the row stays", async (t) => {
  const { h } = await everyTableSeeded();
  t.after(() => h.mf.dispose());
  for (const table of TABLES) {
    const before = JSON.stringify((await h.db.prepare(`SELECT * FROM ${table} ORDER BY rowid`).all()).results);
    assert.notEqual(before, "[]", `${table} has a row to protect`);
    const columns = (await h.db.prepare(`SELECT name FROM pragma_table_info('${table}')`).all()).results.map((row) => row.name);
    const first = `(SELECT min(rowid) FROM ${table})`;
    await assert.rejects(() => h.db.exec(`UPDATE ${table} SET ${columns[0]} = ${columns[0]} WHERE rowid = ${first}`), /append-only/, `${table} UPDATE`);
    await assert.rejects(() => h.db.exec(`DELETE FROM ${table} WHERE rowid = ${first}`), /append-only/, `${table} DELETE`);
    await assert.rejects(() => h.db.exec(`INSERT OR REPLACE INTO ${table} SELECT * FROM ${table} WHERE rowid = ${first}`), undefined, `${table} REPLACE`);
    assert.equal(JSON.stringify((await h.db.prepare(`SELECT * FROM ${table} ORDER BY rowid`).all()).results), before, table);
  }
  // A REPLACE on a second key (a new id, the same idempotency key) deletes nothing either.
  await assert.rejects(() => h.db.exec("INSERT OR REPLACE INTO run SELECT 99, engine, 'rewritten', code_version, started_at, finished_at, result, idempotency_key, request_sha256, rows_written, recorded_at FROM run WHERE id = 1"));
  assert.equal((await h.db.prepare("SELECT job FROM run WHERE id = 1").first()).job, "migration 0001");
});

test("the export takes one cutoff, so a write landing mid-export is left out of every table", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  const seeded = await seedIdentity(h, "registry:cutoff");
  const until = seeded.run_id;
  await writeStatusAssertion(h, "status:after-cutoff");   // lands while the export runs
  const get = async (table, query) => (await (await req(h, `/v1/export/${table}?after=0${query}`, { token: TOKENS.export })).json());
  assert.ok((await get("run", `&until=${until}`)).rows.every((row) => row.id <= until));
  assert.deepEqual((await get("assertion", `&until=${until}`)).rows, []);
  assert.equal((await req(h, "/v1/export/run?after=0", { token: TOKENS.export })).status, 400);
  // a cutoff past the newest run would let a later write into some tables and not others
  assert.equal((await req(h, "/v1/export/run?after=0&until=999999", { token: TOKENS.export })).status, 400);
});

test("a permanent identity conflict is refused for good (422), never asked again (503)", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:names");
  const response = await post(h, TOKENS.registry, withIdentity("registry:same-name", { constellations: [...commonIdentity.constellations, { id: "G", name: "Galileo" }] }));
  assert.equal(response.status, 422);
  assert.match(JSON.stringify(await response.json()), /another constellation has that name/);
});

test("identity keys must have the schema's forms (422 with the reason)", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  const response = await post(h, TOKENS.registry, withIdentity("registry:forms", { sources: [{ id: "Broadcast_Health", name: "x", origin: "operator" }],
    planes: [{ id: "E/9", constellation: "E", name: "2" }] }));
  assert.equal(response.status, 422);
  const text = JSON.stringify(await response.json());
  assert.match(text, /must be lowercase letters/);
  assert.match(text, /must be constellation\/name/);
});

test("who wrote a row and when come from the token and the clock: a body cannot claim them", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:spoof");
  for (const patch of [{ written_by: "attacker" }, { recorded_at: "1970-01-01T00:00:00Z" }]) {
    const { response } = await writeStatusAssertion(h, `status:spoof:${Object.keys(patch)[0]}`, patch);
    assert.equal(response.status, 400);
  }
  const engine = await post(h, TOKENS.registry, { idempotency_key: "registry:engine", run: { ...run(), engine: "decider" } });
  assert.equal(engine.status, 400);
  const { payload } = await writeStatusAssertion(h, "status:honest");
  const row = await h.db.prepare("SELECT a.written_by, r.engine FROM assertion a JOIN run r ON r.id = a.run_id WHERE a.id = ?")
    .bind(Object.values(payload.assertions)[0]).first();
  assert.deepEqual(row, { written_by: "status", engine: "status" });
});

test("a value outside its kind's allowed values is refused", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:values");
  const { response, payload } = await writeStatusAssertion(h, "status:bad-value", { value: "healthy" });
  assert.equal(response.status, 422);
  assert.match(JSON.stringify(payload), /healthy.{0,3} is not allowed for kind 'operating_status'/);
});


test("the row cap counts entity rows too: 2,501 new sources write 5,002 rows and are refused", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  const sources = Array.from({ length: 2501 }, (_, i) => ({ id: `source-${i}`, name: `Source ${i}`, origin: "igs" }));
  const response = await post(h, TOKENS.registry, { idempotency_key: "registry:many", run: run(), identity: { sources } });
  assert.equal(response.status, 413);
});

// ---- Round 5 (gpt-6-astra)

test("a REPLACE that collides on a table's hidden rowid is refused too", async (t) => {
  // Each replacement row is otherwise valid (its id has the right form, its references exist), so only the hidden
  // rowid collision can stop it.
  const { h } = await everyTableSeeded();
  t.after(() => h.mf.dispose());
  const cases = {
    kind: "INSERT OR REPLACE INTO kind (rowid, id, entity_types, value_type, allowed_values, unit, meaning, run_id) SELECT rowid, 'replacement', entity_types, value_type, allowed_values, unit, meaning, run_id FROM kind WHERE id = 'operating_status'",
    block: "INSERT OR REPLACE INTO block (rowid, id, constellation, run_id) SELECT rowid, 'REPL-BLOCK', constellation, run_id FROM block LIMIT 1",
    launch: "INSERT OR REPLACE INTO launch (rowid, id, launched_on, run_id) SELECT rowid, '2099-001', launched_on, run_id FROM launch LIMIT 1",
  };
  for (const [table, sql] of Object.entries(cases)) {
    const before = JSON.stringify((await h.db.prepare(`SELECT * FROM ${table} ORDER BY rowid`).all()).results);
    await assert.rejects(() => h.db.exec(sql), /rowid exists/, table);
    assert.equal(JSON.stringify((await h.db.prepare(`SELECT * FROM ${table} ORDER BY rowid`).all()).results), before, table);
  }
});

test("a value that cannot be put into words is refused (400 or 422), never a 500 retried for ever", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:words");
  const { response } = await writeStatusAssertion(h, "status:tostring", { value: { toString: null } });
  assert.ok([400, 422].includes(response.status), String(response.status));
  const kind = await post(h, TOKENS.status, { idempotency_key: "status:kind-object", run: run(),
    assertions: [{ ref: "a", entity: "E210", kind: { toString: null }, value: "x", valid_from: "2026-12-16T00:00:00Z",
      valid_to: null, observed_at: "2026-12-16T06:00:00Z", basis: "reported", method: null, source: "broadcast-health", evidence: "e", evidence_sha256: null }] });
  assert.ok([400, 403].includes(kind.status), String(kind.status));
  const plane = await post(h, TOKENS.registry, withIdentity("registry:plane-object", { planes: [{ id: "E/2", constellation: "E", name: { toString: null } }] }));
  assert.equal(plane.status, 400);
});

test("an id already held by another kind of entity is refused for good (422), never asked again (503)", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:types-clash");
  const response = await post(h, TOKENS.registry, withIdentity("registry:plane-on-slot",
    { planes: [...commonIdentity.planes, { id: "E/2/B05", constellation: "E", name: "2/B05" }] }));
  assert.equal(response.status, 422);
  assert.match(JSON.stringify(await response.json()), /already a slot/);
});

// ---- Round 5 (DeepSeek Pro): the contract's checks, each proved by a test

const count = async (h, table) => (await h.db.prepare(`SELECT count(*) AS n FROM ${table}`).first()).n;

test("each token writes only its sections; export writes nothing; an unset secret matches no token", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:roles");
  const decision = { ref: "d", entity: "E210", kind: "operating_status", value: "unknown", valid_from: "2026-12-16T00:00:00Z",
    rule: "rule_6_unknown", rule_version: "1", supersedes: null, inputs: [] };
  const forbidden = [[TOKENS.status, { identity: { sources: [] } }], [TOKENS.status, { retractions: [] }], [TOKENS.status, { decisions: [decision] }],
    [TOKENS.registry, { decisions: [decision] }], [TOKENS.decider, { identity: { sources: [] } }], [TOKENS.decider, { assertions: [] }],
    [TOKENS.export, {}]];
  for (const [i, [token, sections]] of forbidden.entries()) {
    const response = await post(h, token, { idempotency_key: `roles:${i}`, run: run(), ...sections });
    assert.equal(response.status, 403, `${i}`);
  }
  const unset = new Miniflare({ modules: true, scriptPath, modulesRoot: new URL(".", import.meta.url).pathname,
    modulesRules: [{ type: "ESModule", include: ["**/*.js"] }], compatibilityDate: "2026-10-01", d1Databases: { DB: "unset" },
    r2Buckets: { SNAPSHOTS: "unset" }, ratelimits: { PUBLIC_READS: { simple: { limit: 60, period: 60 } } },
    bindings: { TOKEN_STATUS: TOKENS.status, TOKEN_DECIDER: "" } });
  t.after(() => unset.dispose());
  for (const token of ["", " ", TOKENS.decider]) {
    const response = await unset.dispatchFetch("https://almanac.opengnss.org/v1/write", { method: "POST",
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" }, body: JSON.stringify({ idempotency_key: "x", run: run() }) });
    assert.equal(response.status, 401, JSON.stringify(token));
  }
});

test("decided_at comes from the clock: a body cannot set it", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:decided");
  const response = await post(h, TOKENS.decider, { idempotency_key: "decider:spoof", run: run(), decisions: [{ ref: "d", entity: "E210",
    kind: "operating_status", value: "unknown", valid_from: "2026-12-16T00:00:00Z", decided_at: "1970-01-01T00:00:00Z",
    rule: "rule_6_unknown", rule_version: "1", supersedes: null, inputs: [] }] });
  assert.equal(response.status, 400);
});

test("a write is all or nothing: its batch failing at the last statement leaves none of its rows", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:atomic-base");
  let batches = 0;
  const db = new Proxy(h.db, { get(target, name) {
    if (name !== "batch") return typeof target[name] === "function" ? target[name].bind(target) : target[name];
    return async (statements) => {
      batches += 1;
      if (batches === 2) {   // another request gives E201's PRN E18 to E210 just before our write lands
        await target.batch([target.prepare("INSERT INTO satellite_identifier (svn, scheme, value, valid_from, run_id) VALUES ('E210', 'PRN', 'E18', '2015-01-01T00:00:00Z', 1)")]);
      }
      return target.batch(statements);
    };
  } });
  const body = JSON.stringify(withIdentity("registry:atomic", { sources: [...commonIdentity.sources, { id: "gcat", name: "GCAT", origin: "gcat" }],
    identifiers: [...commonIdentity.identifiers, { svn: "E201", scheme: "PRN", value: "E19", valid_from: "2026-01-01T00:00:00Z" }] }));
  const response = await handleWrite(new Request("https://almanac.opengnss.org/v1/write", { method: "POST", body }), { DB: db, SNAPSHOTS: h.bucket }, "registry");
  assert.equal(response.status, 422);   // the PRN guard, the batch's last statement, refused it
  assert.equal(await h.db.prepare("SELECT count(*) AS n FROM run WHERE idempotency_key = 'registry:atomic'").first().then((row) => row.n), 0);
  assert.equal(await h.db.prepare("SELECT count(*) AS n FROM source WHERE id = 'gcat'").first().then((row) => row.n), 0);
  assert.equal(await h.db.prepare("SELECT count(*) AS n FROM satellite_identifier WHERE value = 'E19'").first().then((row) => row.n), 0);
});

test("a replay writes nothing", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:once");
  const body = withIdentity("registry:twice-sent", { sources: [...commonIdentity.sources, { id: "gcat", name: "GCAT", origin: "gcat" }] });
  assert.equal((await post(h, TOKENS.registry, body)).status, 200);
  const tables = ["run", "entity", "source", "satellite_identifier"];
  const before = await Promise.all(tables.map((table) => count(h, table)));
  assert.equal((await (await post(h, TOKENS.registry, body)).json()).replayed, true);
  assert.deepEqual(await Promise.all(tables.map((table) => count(h, table))), before);
});

test("the retry after a failed snapshot publishes one, and the pointer names it", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  let fail = true;
  const bucket = { get: (...args) => h.bucket.get(...args),
    put: async (...args) => { if (fail && String(args[0]).startsWith("snapshots/")) { fail = false; throw new Error("down"); } return h.bucket.put(...args); } };
  const body = JSON.stringify(withIdentity("registry:publish-later", {}));
  const call = () => handleWrite(new Request("https://almanac.opengnss.org/v1/write", { method: "POST", body }), { DB: h.db, SNAPSHOTS: bucket }, "registry");
  assert.equal((await call()).status, 503);
  assert.equal(await count(h, "satellite"), 2);   // the batch committed
  const receipt = await (await call()).json();
  const pointer = JSON.parse(await (await h.bucket.get("latest.json")).text());
  assert.equal(pointer.version, receipt.snapshot.version);
  const file = new Uint8Array(await (await h.bucket.get(pointer.key)).arrayBuffer());
  assert.equal(createHash("sha256").update(file).digest("hex"), pointer.sha256);
});

test("every check the contract lists is refused with its reason (422)", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:checks");
  const future = new Date(Date.now() + 10 * 60_000).toISOString().slice(0, 19) + "Z";
  const assertionCases = [
    [{ source: "missing" }, /no source 'missing'/],
    [{ observed_at: future }, /more than 5 minutes in the future/],
    [{ valid_from: "2026-12-17T00:00:00Z", valid_to: "2026-12-16T00:00:00Z" }, /valid_to: must be after valid_from/],
    [{ basis: "projected", method: null }, /required when basis is projected/], [{ evidence: "" }, /evidence: must be non-empty/],
    [{ evidence_sha256: "a".repeat(63) }, /evidence_sha256: must be 64 lowercase hex/],
    [{ kind: "lifecycle_phase", value: "healthy" }, /not allowed for kind 'lifecycle_phase'/],
  ];
  for (const [i, [patch, problem]] of assertionCases.entries()) {
    const { response, payload } = await writeStatusAssertion(h, `status:check:${i}`, patch);
    assert.equal(response.status, 422, `${i} ${JSON.stringify(payload)}`);
    assert.match(JSON.stringify(payload), problem);
  }
  const typo = await post(h, TOKENS.registry, { idempotency_key: "registry:typo-kind", run: run(), assertions: [{ ref: "t", entity: "E210",
    kind: "typo", value: "x", valid_from: "2026-12-16T00:00:00Z", valid_to: null, observed_at: "2026-12-16T06:00:00Z", basis: "reported",
    method: null, source: "broadcast-health", evidence: "e", evidence_sha256: null }] });   // the status token may not even try (403)
  assert.equal(typo.status, 422);
  assert.match(JSON.stringify(await typo.json()), /no kind 'typo'/);
  const one = { ref: "same", entity: "E210", kind: "operating_status", value: "not usable", valid_from: "2026-12-16T00:00:00Z", valid_to: null,
    observed_at: "2026-12-16T06:00:00Z", basis: "reported", method: null, source: "broadcast-health", evidence: "e", evidence_sha256: null };
  const twice = await post(h, TOKENS.status, { idempotency_key: "status:dup-ref", run: run(), assertions: [one, one] });
  assert.equal(twice.status, 422);
  assert.match(JSON.stringify(await twice.json()), /duplicate ref 'same'/);
  const slot = await post(h, TOKENS.registry, withIdentity("registry:foreign-slot", {
    constellations: [...commonIdentity.constellations, { id: "G", name: "GPS" }], planes: [...commonIdentity.planes, { id: "G/A", constellation: "G", name: "A" }],
    slots: [...commonIdentity.slots, { id: "G/A/1", plane: "G/A", name: "1" }],
    slot_periods: [{ svn: "E210", slot: "G/A/1", valid_from: "2026-12-16T07:00:00Z" }] }));
  assert.equal(slot.status, 422);
  assert.match(JSON.stringify(await slot.json()), /outside satellite 'E210' constellation/);
  const e201 = (await writeStatusAssertion(h, "status:e201", { ref: "e201", entity: "E201" })).payload.assertions.e201;
  const e210 = (await writeStatusAssertion(h, "status:e210", { ref: "e210", value: "in service" })).payload.assertions.e210;
  const decisionCases = [
    [{ inputs: [{ assertion: 999999, role: "won", why: "w" }] }, /no assertion '999999'/],
    [{ inputs: [{ assertion: e201, role: "won", why: "w" }] }, /is not about E210\/operating_status/],
    [{ value: "not usable", inputs: [{ assertion: e210, role: "won", why: "w" }] }, /winner value .{0,2}in service.{0,2} does not match/],
    [{ value: "unknown", inputs: [{ assertion: e210, role: "won", why: "w" }] }, /unknown decision must not have a winner/],
    [{ rule: " ", inputs: [{ assertion: e210, role: "won", why: "w" }] }, /rule: must be non-empty/],
  ];
  for (const [i, [patch, problem]] of decisionCases.entries()) {
    const response = await post(h, TOKENS.decider, { idempotency_key: `decider:check:${i}`, run: run(), decisions: [{ ref: "d", entity: "E210",
      kind: "operating_status", value: "in service", valid_from: "2026-12-16T00:00:00Z", rule: "r", rule_version: "1", supersedes: null, ...patch }] });
    assert.equal(response.status, 422, `${i}`);
    assert.match(JSON.stringify(await response.json()), problem);
  }
  const both = { ref: "d", entity: "E210", kind: "operating_status", value: "in service", valid_from: "2026-12-16T00:00:00Z", rule: "r",
    rule_version: "1", supersedes: null, inputs: [{ assertion: e210, role: "won", why: "w" }] };
  const doubled = await post(h, TOKENS.decider, { idempotency_key: "decider:twice-one-key", run: run(), decisions: [both, { ...both, ref: "d2" }] });
  assert.equal(doubled.status, 422);
  assert.match(JSON.stringify(await doubled.json()), /duplicate decision for entity 'E210'/);
  const retract = (key) => post(h, TOKENS.registry, { idempotency_key: key, run: run(), retractions: [{ assertion: e201, reason: "wrong", by: "github:x" }] });
  assert.equal((await retract("registry:retract-1")).status, 200);
  const again = await retract("registry:retract-2");
  assert.equal(again.status, 422);
  assert.match(JSON.stringify(await again.json()), /already retracted/);
});

test("a slower, older decision arriving after a newer one is refused, and the newer stays current", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:older");
  const a = Object.values((await writeStatusAssertion(h, "status:older-1")).payload.assertions)[0];
  const first = await writeDecision(h, { idempotencyKey: "decider:first", assertionId: a, supersedes: null });
  const current = Object.values(first.payload.decisions)[0];
  const b = Object.values((await writeStatusAssertion(h, "status:older-2", { ref: "b", value: "in service" })).payload.assertions)[0];
  const newer = await writeDecision(h, { idempotencyKey: "decider:newer", assertionId: b, supersedes: current, value: "in service", ref: "n" });
  assert.equal(newer.response.status, 200);
  const slow = await writeDecision(h, { idempotencyKey: "decider:slow", assertionId: b, supersedes: current, value: "in service", ref: "s" });
  assert.equal(slow.response.status, 409);
  const trace = await (await req(h, "/v1/trace/E210/operating_status")).json();
  assert.equal(trace.decision.id, Object.values(newer.payload.decisions)[0]);
});

test("the snapshot carries as_of per engine and never a secret field", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:as-of");
  await writeStatusAssertion(h, "status:as-of");
  const pointer = await (await req(h, "/v1/snapshot/latest")).json();
  const text = await (await req(h, `/v1/snapshot/${pointer.key}`)).text();
  const snap = JSON.parse(text);
  assert.match(snap.as_of.status, /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/);
  assert.match(snap.as_of.registry, /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/);
  const failed = await post(h, TOKENS.status, { idempotency_key: "status:failed-later", run: { ...run("failed"), finished_at: iso(0) } });
  assert.equal(failed.status, 200);
  const later = await (await req(h, "/v1/snapshot/latest")).json();
  assert.equal(later.version, pointer.version + 1);
  assert.equal(later.as_of.status, snap.as_of.status, "a failed run read nothing: the time shown stays the last good run's");
  for (const secret of ["idempotency_key", "request_sha256", ...Object.values(TOKENS)]) {
    assert.ok(!text.includes(secret) && !JSON.stringify(pointer).includes(secret), secret);
  }
});

// ---- Round 6 (gpt-6-astra)

test("a decision whose value cannot be put into words is refused (422), never a 500", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:decision-words");
  const a = Object.values((await writeStatusAssertion(h, "status:decision-words")).payload.assertions)[0];
  const response = await post(h, TOKENS.decider, { idempotency_key: "decider:object-value", run: run(), decisions: [{ ref: "d",
    entity: "E210", kind: "operating_status", value: { toString: null }, valid_from: "2026-12-16T00:00:00Z", rule: "r",
    rule_version: "1", supersedes: null, inputs: [{ assertion: a, role: "won", why: "w" }] }] });
  assert.equal(response.status, 422);
});

test("the snapshot's time is D1's, read with its version: a period that has begun is in it", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:db-time");
  const pointer = await (await req(h, "/v1/snapshot/latest")).json();
  const snap = JSON.parse(await (await req(h, `/v1/snapshot/${pointer.key}`)).text());
  const db = (await h.db.prepare("SELECT strftime('%Y-%m-%dT%H:%M:%SZ', 'now') AS now").first()).now;
  assert.ok(snap.published_at <= db && Date.parse(db) - Date.parse(snap.published_at) < 60_000);
  assert.equal(snap.satellites.find((row) => row.svn === "E210").slot, "E/2/B05");
});

// ---- Round 7 (gpt-6-astra)

test("a malformed identity time is refused (400), never a 500 that the client would retry for ever", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:times");
  for (const [i, patch] of [{ slot_periods: [{ svn: "E210", slot: null, valid_from: { toString: null } }] },
    { identifiers: [...commonIdentity.identifiers, { svn: "E210", scheme: "PRN", value: "E05", valid_from: 7 }] },
    { launches: [{ id: "2016-030", launched_on: { toString: null } }, { id: "2014-050" }] }].entries()) {
    const response = await post(h, TOKENS.registry, withIdentity(`registry:bad-time-${i}`, patch));
    assert.equal(response.status, 400, `${i}`);
  }
});

// ---- Round 8 (gpt-6-astra)

test("D1 failing mid-write is retried (503), never refused as the request's fault", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:d1-down");
  const db = new Proxy(h.db, { get(target, name) {
    if (name === "batch") return async () => { throw new TypeError("fetch failed"); };
    return typeof target[name] === "function" ? target[name].bind(target) : target[name];
  } });
  const body = JSON.stringify({ idempotency_key: "status:d1-down", run: run(), assertions: [] });
  const response = await handleWrite(new Request("https://almanac.opengnss.org/v1/write", { method: "POST", body }),
    { DB: db, SNAPSHOTS: h.bucket }, "status");
  assert.equal(response.status, 503);
  assert.equal(response.headers.get("Retry-After"), "5");
});

test("an identical copy that commits while this one is checked: this one gets the receipt, not 409", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:twin");
  const a = Object.values((await writeStatusAssertion(h, "status:twin")).payload.assertions)[0];
  const body = JSON.stringify({ idempotency_key: "decider:twin", run: run(), decisions: [{ ref: "d", entity: "E210", kind: "operating_status",
    value: "not usable", valid_from: "2026-12-16T00:00:00Z", rule: "r", rule_version: "1", supersedes: null,
    inputs: [{ assertion: a, role: "won", why: "w" }] }] });
  const request = () => new Request("https://almanac.opengnss.org/v1/write", { method: "POST", body });
  let twinSent = false;
  const db = new Proxy(h.db, { get(target, name) {
    if (name !== "batch") return typeof target[name] === "function" ? target[name].bind(target) : target[name];
    return async (statements) => {
      if (!twinSent) {   // the twin commits just before this one's lookups
        twinSent = true;
        assert.equal((await handleWrite(request(), { DB: h.db, SNAPSHOTS: h.bucket }, "decider")).status, 200);
      }
      return target.batch(statements);
    };
  } });
  const response = await handleWrite(request(), { DB: db, SNAPSHOTS: h.bucket }, "decider");
  assert.equal(response.status, 200);
  assert.equal((await response.json()).replayed, true);
});

// ---- The answer table (answers.json): every answer the Worker gives is one of its rows, with the class the row names.
// tests/test_almanac_client.py checks the other half: each row's class is what the client does with the batch.

test("every answer is a row of answers.json: refused, retried or a receipt, as its row says", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  const answers = JSON.parse(readFileSync(new URL("./answers.json", import.meta.url), "utf8")).answers;
  const classOf = (response) => answers[String(response.status)]?.client;
  await seedIdentity(h, "registry:table");
  const dropped = new Proxy(h.db, { get(target, name) {
    if (name === "batch") return async () => { throw new TypeError("Network connection lost."); };
    return typeof target[name] === "function" ? target[name].bind(target) : target[name];
  } });
  const write = (body, db = h.db) => handleWrite(new Request("https://almanac.opengnss.org/v1/write", { method: "POST", body: JSON.stringify(body) }),
    { DB: db, SNAPSHOTS: h.bucket }, "registry");
  const first = withIdentity("registry:twice", {});
  const rows = [
    ["body that is not JSON", await raw(h, TOKENS.registry, "{"), "refuse"],
    ["no token", await raw(h, "", "{}"), "hold"],
    ["a wrong URL path", await h.mf.dispatchFetch("https://almanac.opengnss.org/v1/v1/write", { method: "POST", body: "{}" }), "hold"],
    ["a malformed identity time (hour 24)", await write(withIdentity("registry:h24",
      { slot_periods: [{ svn: "E210", slot: "E/1/A01", valid_from: "2026-12-16T24:01:00Z" }] })), "refuse"],
    ["the same key for other bytes", (await write(first), await write({ ...first, run: run("failed") })), "refuse"],
    ["the same request again", await write(first), "receipt"],
    ["a dropped D1 connection", await write(withIdentity("registry:dropped", {}), dropped), "retry"],
    ["anything unexpected", classify(new Error("boom")), "retry"],
  ];
  for (const [what, response, expected] of rows) assert.equal(classOf(response), expected, `${what}: ${response.status}`);
});

// ---- Round 10 (gpt-6-astra)

test("publishing fails after the commit (an R2 body read, a lost pointer race): 503, and the retry gets the receipt", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:publish");
  const failing = [
    { get: async () => ({ text: async () => { throw new TypeError("Network connection lost."); },
                           json: async () => { throw new TypeError("Network connection lost."); }, etag: "x", httpEtag: "\"x\"" }),
      put: (...args) => h.bucket.put(...args) },
    { get: (...args) => h.bucket.get(...args), put: async () => { throw new Error("latest.json moved on three times"); } },
  ];
  for (const [index, bucket] of failing.entries()) {
    const body = JSON.stringify({ idempotency_key: `registry:publish-${index}`, run: run(), identity: {} });
    const request = () => new Request("https://almanac.opengnss.org/v1/write", { method: "POST", body });
    const first = await handleWrite(request(), { DB: h.db, SNAPSHOTS: bucket }, "registry");
    assert.equal(first.status, 503, `case ${index}`);
    assert.equal(first.headers.get("Retry-After"), "5");
    const again = await handleWrite(request(), { DB: h.db, SNAPSHOTS: h.bucket }, "registry");
    assert.equal(again.status, 200, `case ${index}`);
    assert.equal((await again.json()).replayed, true);
  }
});

test("the same key with other bytes, racing: 409 (never 422), and a null identity section is 400", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:race409");
  const body = (job) => JSON.stringify({ idempotency_key: "registry:k", run: { ...run(), job }, identity: {} });
  const request = (job) => new Request("https://almanac.opengnss.org/v1/write", { method: "POST", body: body(job) });
  let raced = false;
  const db = new Proxy(h.db, { get(target, name) {
    if (name !== "batch") return typeof target[name] === "function" ? target[name].bind(target) : target[name];
    return async (statements) => {
      if (!raced && statements.length > 1) {   // the other request commits just before this one writes
        raced = true;
        assert.equal((await handleWrite(request("A"), { DB: h.db, SNAPSHOTS: h.bucket }, "registry")).status, 200);
      }
      return target.batch(statements);
    };
  } });
  assert.equal((await handleWrite(request("B"), { DB: db, SNAPSHOTS: h.bucket }, "registry")).status, 409);
  const nullIdentity = JSON.stringify({ idempotency_key: "registry:null", run: run(), identity: null });
  assert.equal((await handleWrite(new Request("https://almanac.opengnss.org/v1/write", { method: "POST", body: nullIdentity }),
    { DB: h.db, SNAPSHOTS: h.bucket }, "registry")).status, 400);
});

test("a snapshot is a function of the database alone: no clock, so the same version gives the same bytes", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h, "registry:cutoff");
  const seen = [];
  const db = new Proxy(h.db, { get(target, name) {
    if (name === "prepare") return (sql) => { seen.push(sql); return target.prepare(sql); };
    return typeof target[name] === "function" ? target[name].bind(target) : target[name];
  } });
  const first = await buildSnapshot({ DB: db, SNAPSHOTS: h.bucket });
  await new Promise((resolve) => setTimeout(resolve, 1100));   // a later publisher, a second on
  const second = await buildSnapshot({ DB: h.db, SNAPSHOTS: h.bucket });
  assert.equal(seen.filter((sql) => sql.includes("'now'")).length, 0);
  assert.deepEqual(second, first);
});

test("a body D1 could not store (a field near 2 MB) is refused 400, never retried for ever", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  const evidence = "x".repeat(1_950_000);   // under the old 2 MiB limit, over D1's 2,000,000-byte row once stored
  const response = await raw(h, TOKENS.status, JSON.stringify({ idempotency_key: "status:big", run: run(), assertions: [{ evidence }] }));
  assert.equal(response.status, 400);
});

test("a body over the limit is refused before it is held twice: by its Content-Length, unread", async () => {
  let read = false;
  const request = { headers: new Headers({ "Content-Length": "70000000" }), arrayBuffer: async () => { read = true; return new ArrayBuffer(0); } };
  const response = await handleWrite(request, { DB: {}, SNAPSHOTS: {} }, "status");
  assert.equal(response.status, 400);
  assert.equal(read, false);
});

test("every role's secret is compared whatever the token, and an export cursor past a safe integer is refused", async (t) => {
  const read = [];
  const env = new Proxy({ TOKEN_STATUS: "s", TOKEN_RISK: "risk", TOKEN_REGISTRY: "r", TOKEN_DECIDER: "d", TOKEN_EXPORT: "e" },
    { get(target, name) { read.push(name); return target[name]; } });
  assert.equal(resolveRole(new Request("https://x/", { headers: { Authorization: "Bearer s" } }), env), "status");
  assert.equal(new Set(read.filter((name) => String(name).startsWith("TOKEN_"))).size, 5);
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  assert.equal((await req(h, "/v1/export/run?after=99999999999999999999&until=1", { token: TOKENS.export })).status, 400);
});

// Risk v1 shares the same append-only API and snapshot.
test("risk token accepts only risk assertions; all three entity types and words round-trip", async (t) => {
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h);
  const added = await req(h, "/v1/write", { method: "POST", token: TOKENS.registry,
    body: { idempotency_key: "registry:risk-source", run: run(), identity: { sources: [
      { id: "risk-engine", name: "OpenGNSS risk rules v1", origin: "opengnss" }] } } });
  assert.equal(added.status, 200);
  const evidence = JSON.stringify({ snapshot: { version: 42, sha256: "a".repeat(64) },
    findings: [{ word: "high", says: "6 of 10 reach design life Nov 2027 – Sep 2028.", rule: "P2", used: ["members"] }],
    inputs: { members: ["E210"] } });
  for (const [index, value] of ["low", "moderate", "high", "out of service", "no data"].entries()) {
    const assertions = ["E210", "E/2", "E"].map(entity => ({ ref: `${entity}/risk`, entity, kind: "risk", value,
      valid_from: iso(), observed_at: iso(), basis: "projected", method: "risk rules v1 (almanac/risk.py)",
      source: "risk-engine", evidence, evidence_sha256: "b".repeat(64) }));
    const body = { idempotency_key: `risk:${index}`, run: run(), assertions };
    const written = await req(h, "/v1/write", { method: "POST", token: TOKENS.risk, body });
    assert.equal(written.status, 200, JSON.stringify(await written.clone().json()));
    const receipt = await written.json();
    assert.equal((await req(h, "/v1/write", { method: "POST", token: TOKENS.status, body })).status, 403);
    const decisions = [];
    for (const assertion of assertions) {
      const held = await h.db.prepare("SELECT id FROM decision WHERE entity_id = ? AND kind = 'risk' ORDER BY id DESC LIMIT 1").bind(assertion.entity).first();
      decisions.push({ ref: assertion.ref, entity: assertion.entity, kind: "risk", value, valid_from: iso(),
        rule: "risk_1_engine", rule_version: "1", supersedes: held?.id ?? null,
        inputs: [{ assertion: receipt.assertions[assertion.ref], role: "won", why: "risk engine" }] });
    }
    const decided = await req(h, "/v1/write", { method: "POST", token: TOKENS.decider,
      body: { idempotency_key: `decider:risk-${index}`, run: run(), decisions } });
    assert.equal(decided.status, 200);
    const snap = await buildSnapshot({ DB: h.db });
    assert.ok(snap.decisions.every(d => d.evidence === evidence && d.inputs[0].source.origin === "opengnss"));
    assert.ok(snap.as_of.risk);
  }
  for (const section of ["identity", "decisions", "retractions"]) {
    const forbidden = await req(h, "/v1/write", { method: "POST", token: TOKENS.risk,
      body: { idempotency_key: `risk:forbidden-${section}`, run: run(), [section]: section === "identity" ? {} : [] } });
    assert.equal(forbidden.status, 403);
  }
  const forbiddenKind = await req(h, "/v1/write", { method: "POST", token: TOKENS.risk,
    body: { idempotency_key: "risk:status", run: run(), assertions: [{ kind: "operating_status" }] } });
  assert.equal(forbiddenKind.status, 403);
});

test("risk unknown is only a decider value; missing risk secrets authenticate nobody", async (t) => {
  assert.equal(resolveRole(new Request("https://example.test", { headers: { Authorization: "Bearer token-risk" } }), {}), null);
  const h = await createHarness();
  t.after(() => h.mf.dispose());
  await seedIdentity(h);
  const decision = await req(h, "/v1/write", { method: "POST", token: TOKENS.decider,
    body: { idempotency_key: "decider:risk-unknown", run: run(), decisions: [{ ref: "E/risk", entity: "E", kind: "risk",
      value: "unknown", valid_from: iso(), rule: "risk_2_unknown", rule_version: "1", supersedes: null, inputs: [] }] } });
  assert.equal(decision.status, 200);
  const snap = await buildSnapshot({ DB: h.db });
  assert.equal(snap.decisions[0].evidence, null);
  assert.deepEqual(snap.decisions[0].inputs, []);
  const invalid = await req(h, "/v1/write", { method: "POST", token: TOKENS.risk,
    body: { idempotency_key: "risk:invalid", run: run(), assertions: [{ ref: "x", entity: "E/2/B05", kind: "risk",
      value: "unknown", valid_from: iso(), observed_at: iso(), basis: "projected", method: "risk rules v1",
      source: "broadcast-health", evidence: "x" }] } });
  assert.equal(invalid.status, 422);
  const problems = (await invalid.json()).problems.join(" ");
  assert.match(problems, /does not apply/);
  assert.match(problems, /not allowed/);
});
