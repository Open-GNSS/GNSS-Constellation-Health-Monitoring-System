// Integration tests for the Almanac Worker using Miniflare + real D1/R2 bindings.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { Miniflare } from "miniflare";
import { handleWrite } from "./write.js";
import { publishSnapshot } from "./snapshot.js";

const scriptPath = new URL("./worker.js", import.meta.url).pathname;
const migrationSql = readFileSync(new URL("./migrations/0001_core.sql", import.meta.url), "utf8");
const migrationStatements = (() => {
  const cleanedLines = migrationSql.split("\n").map((line) => line.replace(/--.*$/, "").trim());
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
        rule: "rule_2_broadcast_health",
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

  const inserts = [];
  for (let i = 0; i < 5001; i += 1) {
    inserts.push(
      h.db.prepare(
        "INSERT INTO run (engine, job, code_version, started_at, finished_at, result, idempotency_key, request_sha256, rows_written, recorded_at) " +
        "VALUES ('registry', 'bulk', 'v1', ?, ?, 'ok', ?, ?, 0, ?)"
      ).bind("2026-01-01T00:00:00Z", "2026-01-01T00:00:01Z", `bulk:${i}`, "0".repeat(64), "2026-01-01T00:00:01Z")
    );
  }
  for (let start = 0; start < inserts.length; start += 500) {
    await h.db.batch(inserts.slice(start, start + 500));
  }

  const page1 = await req(h, "/v1/export/run?after=0", { token: TOKENS.export });
  assert.equal(page1.status, 200);
  const page1Json = await json(page1);
  assert.equal(page1Json.table, "run");
  assert.equal(page1Json.rows.length, 5000);
  assert.ok(page1Json.next !== null);

  const page2 = await req(h, `/v1/export/run?after=${page1Json.next}`, { token: TOKENS.export });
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
    "VALUES (1, ?, 'E210', 'operating_status', 'unknown', '2026-12-16T00:00:00Z', '2026-12-16T00:00:00Z', 'rule_5_unknown', '1', NULL, 'decider')"
  ).bind(ref).run();
  await insert("first");
  await assert.rejects(() => insert("second"), /decision\.entity_id, decision\.kind/);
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
                  valid_from: "2026-12-16T00:00:00Z", rule: "rule_5_unknown", rule_version: "1", supersedes: null, inputs: [] }] } });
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
