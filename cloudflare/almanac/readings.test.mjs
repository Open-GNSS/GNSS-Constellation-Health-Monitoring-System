// The news engine's record: who may write it, what is refused, and that what a model cost stays private.
import assert from "node:assert/strict";
import { test } from "node:test";
import { createHash } from "node:crypto";
import { gzipSync } from "node:zlib";
import { localWorker, migrationStatements } from "./local_worker.mjs";
import { PUBLIC_FIELDS } from "./readings.js";

const PRIVATE = ["outcome", "reason", "model", "prompt_version", "tokens_in", "tokens_cached", "tokens_out", "cost_usd", "duration_ms", "rules_answer"];
const TOKENS = { TOKEN_NEWS: "t-news", TOKEN_STATUS: "t-status", TOKEN_REGISTRY: "t-registry", TOKEN_DECIDER: "t-decider", TOKEN_RISK: "t-risk", TOKEN_EXPORT: "t-export" };

async function harness(t, { newsWrites = 60 } = {}) {
  const mf = localWorker({
    d1Databases: { DB: "readings-test" }, r2Buckets: { SNAPSHOTS: "readings-test" }, bindings: TOKENS,
    ratelimits: { PUBLIC_READS: { namespace_id: "1", simple: { limit: 60, period: 60 } }, PUBLIC_FILES: { namespace_id: "2", simple: { limit: 60, period: 60 } },
      NEWS_WRITES: { namespace_id: "3", simple: { limit: newsWrites, period: 60 } } },
  });
  t.after(() => mf.dispose());
  const db = await mf.getD1Database("DB");
  for (const statement of migrationStatements) await db.exec(statement);
  const call = (path, options = {}) => mf.dispatchFetch(`https://almanac.opengnss.org${path}`, options);
  const write = (body, token = TOKENS.TOKEN_NEWS) => call("/v1/write", { method: "POST", headers: { Authorization: `Bearer ${token}` }, body: typeof body === "string" ? body : JSON.stringify(body) });
  return { db, call, write };
}

const iso = (ms) => new Date(Date.now() + ms).toISOString().slice(0, 19) + "Z";
const sha = (n) => String(n).padStart(64, "0");
const reading = (n = 1, over = {}) => ({
  item_address: `https://news.example/${n}`, text_sha256: sha(n), constellation: "NavIC", constellation_words: "NVS-03", kind: "satellite status",
  kind_words: "is now operational", news_group: "changes the constellation", item_use: "page", rocket: null, satellites: null,
  outcome: "passed", reason: null, model: "secret-model-name", prompt_version: "secret-prompt-7", tokens_in: 643, tokens_cached: 400, tokens_out: 54,
  cost_usd: 0.000257731, duration_ms: 987654, rules_answer: "{\"group\":\"secret-rules-group\"}", read_at: iso(-60_000), ...over,
});
const failed = (n, over = {}) => reading(n, { constellation: null, constellation_words: null, kind: null, kind_words: null, news_group: null, item_use: null,
  outcome: "failed", reason: "secret-timeout", tokens_in: null, tokens_cached: null, tokens_out: null, cost_usd: null, ...over });
const batch = (key, readings) => ({ idempotency_key: key, run: { job: "publish-news", code_version: "abc", started_at: iso(-90_000), finished_at: iso(-30_000), result: "ok" }, news_readings: readings });

test("a reading is stored whole, and the same request again writes nothing", async (t) => {
  const { db, write } = await harness(t);
  const body = batch("news:1", [reading(1), failed(2)]);
  const first = await (await write(body)).json();
  assert.equal(first.rows_written, 2);
  const again = await (await write(body)).json();
  assert.deepEqual([again.replayed, again.run_id], [true, first.run_id]);
  const { results } = await db.prepare("SELECT * FROM news_reading ORDER BY id").all();
  assert.equal(results.length, 2);
  const { id, run_id, ...stored } = results[0];
  assert.deepEqual([id, run_id], [1, first.run_id]);
  assert.deepEqual(stored, { ...reading(1), read_at: body.news_readings[0].read_at });
});

test("only the news token writes readings, and it writes nothing else", async (t) => {
  const { db, call, write } = await harness(t);
  for (const token of ["TOKEN_STATUS", "TOKEN_RISK", "TOKEN_REGISTRY", "TOKEN_DECIDER", "TOKEN_EXPORT"]) {
    assert.equal((await write(batch(`x:${token}`, [reading()]), TOKENS[token])).status, 403, token);
  }
  assert.equal((await write(batch("x:none", [reading()]), "wrong")).status, 401);
  for (const section of ["identity", "assertions", "decisions", "retractions"]) {
    assert.equal((await write({ ...batch(`x:${section}`, [reading()]), [section]: section === "identity" ? {} : [] })).status, 403, section);
  }
  assert.equal((await call("/v1/files", { method: "POST", headers: { Authorization: "Bearer t-news" }, body: "{}" })).status, 403);
  for (const table of ["run", "assertion", "decision", "source"]) {
    assert.equal((await call(`/v1/export/${table}?until=1`, { headers: { Authorization: "Bearer t-news" } })).status, 403, table);
  }
  assert.equal((await db.prepare("SELECT count(*) AS n FROM news_reading").first()).n, 0);
});

test("a news search's long address fits (the longest of 540 was 894 characters on 28 Dec 2026), and 2,001 characters do not", async (t) => {
  const { write } = await harness(t);
  const address = (length) => "https://news.google.com/".padEnd(length, "a");
  assert.equal((await write(batch("news:long", [reading(1, { item_address: address(2000) })]))).status, 200);
  assert.equal((await write(batch("news:longer", [reading(2, { item_address: address(2001) })]))).status, 422);
});

test("the news engine reads its own record whole, and no other writer does", async (t) => {
  const { call, write } = await harness(t);
  await write(batch("news:1", [reading(1), failed(2), reading(3, { outcome: "turned down", reason: "why" })]));
  const own = await call("/v1/export/news_reading?until=2", { headers: { Authorization: "Bearer t-news" } });
  assert.equal(own.status, 200);
  assert.deepEqual((await own.json()).rows.map((row) => [row.outcome, row.model]), [["passed", "secret-model-name"], ["failed", "secret-model-name"], ["turned down", "secret-model-name"]]);
  for (const token of ["t-status", "t-risk", "t-registry", "t-decider"]) {
    assert.equal((await call("/v1/export/news_reading?until=2", { headers: { Authorization: `Bearer ${token}` } })).status, 403, token);
  }
});

test("what a model cost, how it did and which it was is in no public answer", async (t) => {
  const { call, write } = await harness(t);
  // One decision, so that trace and history have an answer to give.
  const body = (key, rest) => ({ idempotency_key: key, run: batch("", []).run, ...rest });
  // Each reply is read at once: one left unread while others come can be thrown away by the test's own client.
  const seed = async (reply) => assert.equal(reply.status, 200, await reply.text());
  await seed(await write(body("r", { identity: { constellations: [{ id: "G", name: "GPS" }], sources: [{ id: "s", name: "S", origin: "o" }] } }), TOKENS.TOKEN_REGISTRY));
  await seed(await write(body("a", { assertions: [{ ref: "a", entity: "G", kind: "risk", value: "low", valid_from: iso(-60_000), valid_to: null,
    observed_at: iso(-60_000), basis: "projected", method: "m", source: "s", evidence: "e", evidence_sha256: null }] }), TOKENS.TOKEN_RISK));
  await seed(await write(body("d", { decisions: [{ ref: "d", entity: "G", kind: "risk", value: "low", valid_from: iso(-60_000), rule: "r", rule_version: "1",
    supersedes: null, inputs: [{ assertion: 1, role: "won", why: "w" }] }] }), TOKENS.TOKEN_DECIDER));
  // And one published file, so that the list of files has one too.
  const bytes = gzipSync("{}");
  const hash = createHash("sha256").update(bytes).digest("hex");
  const headers = { Authorization: `Bearer ${TOKENS.TOKEN_REGISTRY}` };
  await seed(await call(`/v1/files/orbit_gap/current/${hash}.json.gz`, { method: "PUT", headers, body: bytes }));
  await seed(await call("/v1/files", { method: "POST", headers, body: JSON.stringify({ run: "1", made_at: iso(-60_000), files: [{ name: "orbit_gap", day: null, sha256: hash }] }) }));
  await write(batch("news:1", [reading(1), failed(2),
    reading(3, { outcome: "turned down", reason: "secret-reason" }), reading(4, { outcome: "held", reason: "secret-orders" })]));
  assert.deepEqual(PUBLIC_FIELDS.filter((field) => PRIVATE.includes(field)), []);

  const answer = await (await call("/v1/news-readings")).json();
  assert.deepEqual(answer.readings.map((row) => row.item_address), ["https://news.example/1"]);   // only what passed
  assert.deepEqual(Object.keys(answer.readings[0]), PUBLIC_FIELDS);

  const pointer = await (await call("/v1/snapshot/latest")).json();
  for (const path of ["/v1/news-readings", "/v1/snapshot/latest", `/v1/snapshot/${pointer.key}`, "/v1/files", "/v1/health", "/v1/trace/G/risk",
    "/v1/history/G/risk", "/v1/trace/news_reading/risk", "/v1/history/news_reading/risk", "/v1/export/news_reading?until=9"]) {
    const reply = await call(path);
    assert.equal(reply.status, path.includes("export") ? 401 : path.includes("/news_reading/") ? 404 : 200, path);
    const text = await reply.text();
    assert.doesNotMatch(text, /secret-|987654|0\.000257731/, path);
    for (const field of PRIVATE) assert.ok(!text.includes(`"${field}"`), `${path}: ${field}`);
  }
  const all = await (await call("/v1/export/news_reading?until=5", { headers: { Authorization: "Bearer t-export" } })).json();
  assert.deepEqual([all.rows.length, all.rows[0].model], [4, "secret-model-name"]);   // the engine's owner still sees all of it
});

test("the public list is read page by page and asks for a plain number", async (t) => {
  const { call, write } = await harness(t);
  for (const from of [1, 201, 401]) await write(batch(`news:${from}`, Array.from({ length: from === 401 ? 101 : 200 }, (_, i) => reading(from + i))));
  const first = await (await call("/v1/news-readings")).json();
  assert.deepEqual([first.readings.length, first.next], [500, 500]);
  const second = await (await call("/v1/news-readings?after=500")).json();
  assert.deepEqual([second.readings.map((row) => row.id), second.next], [[501], null]);
  for (const after of ["-1", "x", "1e3", "99999999999999999"]) assert.equal((await call(`/v1/news-readings?after=${after}`)).status, 400, after);
  assert.equal((await call("/v1/news-readings", { method: "POST" })).status, 405);
});

test("a value outside the form is refused, and the whole request with it", async (t) => {
  const { db, write } = await harness(t);
  const cases = [
    [400, { surprise: 1 }], [400, { tokens_in: "643" }], [400, { item_address: 7 }], [400, { cost_usd: "0.1" }], [400, { rules_answer: { group: "x" } }],
    [422, { constellation: "Starlink" }], [422, { kind: "launch" }], [422, { news_group: "gossip" }], [422, { item_use: "maybe" }], [422, { outcome: "fine" }],
    [422, { item_address: "" }], [422, { item_address: `https://x/${"a".repeat(2000)}` }], [422, { constellation_words: "a".repeat(201) }],
    [422, { text_sha256: "ABC" }], [422, { read_at: "2026-02-30T00:00:00Z" }], [422, { read_at: iso(3_600_000) }],
    [422, { tokens_in: -1 }], [422, { tokens_in: 1.5 }], [422, { tokens_cached: 644 }], [422, { cost_usd: -0.1 }], [422, { duration_ms: -5 }],
    [422, { cost_usd: 1001 }], [422, failed(2, { tokens_cached: 1 })], [422, failed(2, { tokens_cached: 0 })], [422, { model: "a\u0000" }],
    [422, { rules_answer: "not json" }], [422, { model: "" }],
    [422, { constellation: null }],                          // it passed without an answer
    [422, { cost_usd: null }],                               // it answered, so its cost is known
    [422, { reason: "why" }],                                // it passed for a reason to turn it down
    [422, { outcome: "turned down" }],                       // turned down without a reason
    [422, { outcome: "failed", reason: "timed out" }],       // no answer, yet it carries one
  ];
  for (const [i, [status, over]] of cases.entries()) {
    const reply = await write(batch(`bad:${i}`, [reading(1), reading(2, over)]));
    assert.equal(reply.status, status, `${JSON.stringify(over).slice(0, 80)}: ${await reply.text()}`);
  }
  const endless = JSON.stringify(batch("bad:endless", [reading(1)])).replace("0.000257731", "1e400");   // JSON reads it as Infinity
  assert.equal((await write(endless)).status, 422);
  const twice = await write(batch("bad:twice", [reading(1), reading(1)]));
  assert.equal(twice.status, 422);
  assert.match(await twice.text(), /that text has an answer by this model and prompt/);
  const { surprise, ...missing } = { ...reading(2), surprise: 0 };
  delete missing.duration_ms;
  assert.equal((await write(batch("bad:missing", [missing]))).status, 400);
  assert.equal((await write(batch("bad:null", [null]))).status, 400);
  assert.equal((await db.prepare("SELECT count(*) AS n FROM news_reading").first()).n, 0);
});

test("one answer per text, model and prompt; a failed attempt may be tried again, and another model may read the same text", async (t) => {
  const { db, write } = await harness(t);
  assert.equal((await write(batch("a", [failed(1)]))).status, 200);
  assert.equal((await write(batch("b", [failed(1), reading(1)]))).status, 200);
  assert.equal((await write(batch("c", [reading(1)]))).status, 422);
  assert.equal((await write(batch("d", [reading(1, { model: "another" }), reading(1, { prompt_version: "8" }), reading(1, { text_sha256: sha(9) })]))).status, 200);
  assert.equal((await db.prepare("SELECT count(*) AS n FROM news_reading").first()).n, 6);
});

test("the table refuses changes, deletions and replacements", async (t) => {
  const { db, write } = await harness(t);
  await write(batch("a", [reading(1)]));
  const columns = Object.keys(reading()).join(", ");
  const replace = (id) => `INSERT OR REPLACE INTO news_reading (id, run_id, ${columns}) SELECT ${id}, run_id, ${columns} FROM news_reading`;
  for (const sql of ["UPDATE news_reading SET model = 'x'", "DELETE FROM news_reading", replace("id"), replace("id + 1")]) {
    await assert.rejects(db.prepare(sql).run(), /append-only|that/, sql);
  }
  assert.equal((await db.prepare("SELECT model FROM news_reading").first()).model, "secret-model-name");
});

test("the public read steps over the rows that did not pass, however many", async (t) => {
  const { db } = await harness(t);
  const { results } = await db.prepare(`EXPLAIN QUERY PLAN SELECT ${PUBLIC_FIELDS.join(", ")} FROM news_reading WHERE id > 0 AND outcome = 'passed' ORDER BY id LIMIT 501`).all();
  assert.deepEqual(results.map((row) => row.detail), ["SEARCH news_reading USING INDEX news_reading_passed (id>?)"]);
});

test("the table itself refuses a cost without end and cached tokens of an unknown total", async (t) => {
  const { db, write } = await harness(t);
  await write(batch("a", [failed(1)]));
  const columns = Object.keys(reading()).join(", ");
  for (const [field, value] of [["cost_usd", "9e999"], ["tokens_cached", "1"]]) {
    const values = columns.replace(new RegExp(`\\b${field}\\b`), value);
    await assert.rejects(db.prepare(`INSERT INTO news_reading (run_id, ${columns}) SELECT run_id, ${values} FROM news_reading`).run(), /CHECK/, field);
  }
});

test("too many readings, or requests, are refused", async (t) => {
  const { write } = await harness(t, { newsWrites: 2 });
  assert.equal((await write(batch("big", Array.from({ length: 201 }, (_, i) => reading(i))))).status, 413);
  const answers = [];
  for (let i = 1; i <= 3; i += 1) answers.push(await write(batch(`n:${i}`, [reading(i)])));
  assert.equal(answers.at(-1).status, 429);
  assert.equal(answers.at(-1).headers.get("Retry-After"), "60");
  assert.equal((await write(batch("n:1", [reading(1)]))).status, 429);   // a repeat counts too
  const { news_readings, ...empty } = batch("empty", []);
  assert.equal((await write(empty)).status, 429);   // a request without readings still writes a run
});
