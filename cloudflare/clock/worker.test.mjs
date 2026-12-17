// The clock's matching, starting, logging and pinging, with a stand-in for GitHub and Healthchecks.io.
// Run: node --test cloudflare/clock/
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { test } from "node:test";
import { CHECK, TABLE_URL, matches, tick as workerTick } from "./worker.js";

const TABLE = JSON.parse(readFileSync(new URL("../../evidence/schedule.json", import.meta.url), "utf8"));
const at = (text) => new Date(text);

function almanac({ status = 404, pointer = { as_of: { status: "2026-12-16T00:01:00Z" } }, error } = {}) {
  const seen = [];
  return {
    seen,
    async fetch(url) {
      seen.push(url);
      if (error) throw error;
      return new Response(JSON.stringify(pointer), { status });
    },
  };
}

// Old clock cases have no published pointer; watchdog cases supply their own binding below.
const tick = (at, env, fetcher) => workerTick(at, { ALMANAC: almanac(), ...env }, fetcher);

// Answers the table, then whatever `dispatch` says for each start; records every request.
function github({ table = TABLE, tableStatus = 200, dispatch = 204 } = {}) {
  const seen = [];
  const fetcher = async (url, options = {}) => {
    seen.push({ url, method: options.method ?? "GET", headers: options.headers ?? {}, body: options.body });
    if (url === TABLE_URL) return new Response(JSON.stringify(table), { status: tableStatus });
    if (url.startsWith("https://hc-ping.com/")) return new Response("OK");
    return new Response(dispatch === 204 ? null : "Bad credentials", { status: dispatch });
  };
  return { fetcher, seen };
}

const quiet = (run) => async () => {   // the Worker logs each line; keep test output readable
  const { log, error } = console;
  console.log = console.error = () => {};
  try { await run(); } finally { Object.assign(console, { log, error }); }
};

test("a cron line names the minutes it should", () => {
  assert.equal(matches("15 */2 * * *", at("2026-12-16T04:15:00Z")), true);
  assert.equal(matches("15 */2 * * *", at("2026-12-16T05:15:00Z")), false);
  assert.equal(matches("15 */2 * * *", at("2026-12-16T04:20:00Z")), false);
  assert.equal(matches("0 1 * * 0", at("2026-12-20T01:00:00Z")), true);    // 20 Dec 2026 is a Sunday
  assert.equal(matches("0 1 * * 0", at("2026-12-21T01:00:00Z")), false);
  assert.equal(matches("5,35 1-3 * * *", at("2026-12-16T02:35:00Z")), true);
  assert.throws(() => matches("15 */0 * * *", at("2026-12-16T04:15:00Z")));
  assert.throws(() => matches("15 * * *", at("2026-12-16T04:15:00Z")));
});

test("every line of the real table fires in a week of 5-minute ticks, and no two lines share a tick", () => {
  const fired = new Map();
  for (let minute = 0; minute < 7 * 24 * 60; minute += 5) {
    const tickAt = new Date(Date.UTC(2026, 11, 20) + minute * 60_000);
    const due = TABLE.jobs.filter((job) => matches(job.cron, tickAt));
    assert.ok(due.length <= 1, `${tickAt.toISOString()} starts ${due.length} jobs at once`);
    for (const job of due) fired.set(job, (fired.get(job) ?? 0) + 1);
  }
  for (const job of TABLE.jobs) assert.ok(fired.get(job), `${job.workflow} ${job.group} '${job.cron}' never fires`);
});

test("every watched engine has a real workflow with workflow_dispatch", () => {
  assert.deepEqual(TABLE.watch.map((row) => row.engine), ["status"]);
  for (const row of TABLE.watch) {
    const path = new URL(`../../.github/workflows/${row.workflow}`, import.meta.url);
    assert.ok(existsSync(path), `${row.workflow} does not exist`);
    assert.match(readFileSync(path, "utf8"), /workflow_dispatch:/);
    assert.ok(row.cadence_hours > 0 && row.grace_hours >= 0 && row.why);
  }
});

test("the nightly export is due at 04:35 UTC and uses the existing tick", () => {
  assert.equal(TABLE.jobs.find((row) => row.workflow === "almanac-export.yml").cron, "35 4 * * *");
  const config = readFileSync(new URL("./wrangler.toml", import.meta.url), "utf8");
  assert.match(config, /crons = \["\*\/5 \* \* \* \*"\]/);
  assert.match(config, /\[\[services\]\]\s+binding = "ALMANAC"\s+service = "opengnss-almanac"/);
});

test("a due archive group is started on main with its group, with the token", quiet(async () => {
  const { fetcher, seen } = github();
  const result = await tick(at("2026-12-16T04:15:00Z"), { GITHUB_TOKEN: "token-1\n" }, fetcher);

  assert.deepEqual(result, { lines: ["started archive.yml orbital"], failed: false });
  const start = seen.find((request) => request.method === "POST");
  assert.equal(start.url, "https://api.github.com/repos/Open-GNSS/GNSS-Constellation-Health-Monitoring-System/actions/workflows/archive.yml/dispatches");
  assert.equal(start.headers.Authorization, "Bearer token-1");
  assert.deepEqual(JSON.parse(start.body), { ref: "main", inputs: { group: "orbital" } });
}));

test("another workflow is started without inputs", quiet(async () => {
  const { fetcher, seen } = github();
  await tick(at("2026-12-16T06:00:00Z"), { GITHUB_TOKEN: "token-1" }, fetcher);

  const start = seen.find((request) => request.method === "POST");
  assert.ok(start.url.endsWith("/rinex-check.yml/dispatches"));
  assert.deepEqual(JSON.parse(start.body), { ref: "main" });
}));

test("a minute with nothing due starts nothing and pings nothing", quiet(async () => {
  const { fetcher, seen } = github();
  const result = await tick(at("2026-12-16T04:10:00Z"), { GITHUB_TOKEN: "token-1", HEALTHCHECKS_PING_KEY: "key-1" }, fetcher);

  assert.deepEqual(result, { lines: [], failed: false });
  assert.deepEqual(seen.map((request) => request.url), [TABLE_URL]);
}));

test("a start that worked pings the clock check with /0 and the log line", quiet(async () => {
  const { fetcher, seen } = github();
  await tick(at("2026-12-16T04:15:00Z"), { GITHUB_TOKEN: "token-1", HEALTHCHECKS_PING_KEY: "key-1\n" }, fetcher);

  const ping = seen.at(-1);
  assert.equal(ping.url, `https://hc-ping.com/key-1/${CHECK}/0`);
  assert.equal(ping.body, "2026-12-16T04:15Z started archive.yml orbital");
}));

test("a start GitHub refuses is a failure: logged, and pinged as /1 with GitHub's answer", quiet(async () => {
  const { fetcher, seen } = github({ dispatch: 401 });
  const result = await tick(at("2026-12-16T04:15:00Z"), { GITHUB_TOKEN: "old", HEALTHCHECKS_PING_KEY: "key-1" }, fetcher);

  assert.equal(result.failed, true);
  assert.deepEqual(result.lines, ["FAILED to start archive.yml orbital: GitHub answered 401: Bad credentials"]);
  assert.equal(seen.at(-1).url, `https://hc-ping.com/key-1/${CHECK}/1`);
}));

test("without a token nothing is sent to GitHub and the tick fails", quiet(async () => {
  const { fetcher, seen } = github();
  const result = await tick(at("2026-12-16T04:15:00Z"), {}, fetcher);

  assert.deepEqual(result, { lines: ["FAILED to start archive.yml orbital: the GITHUB_TOKEN secret is not set"], failed: true });
  assert.equal(seen.some((request) => request.method === "POST"), false);   // and no key, so no ping
}));

test("a table that cannot be read is a failure, pinged, and starts nothing", quiet(async () => {
  const { fetcher, seen } = github({ tableStatus: 404 });
  const result = await tick(at("2026-12-16T04:15:00Z"), { GITHUB_TOKEN: "token-1", HEALTHCHECKS_PING_KEY: "key-1" }, fetcher);

  assert.equal(result.failed, true);
  assert.match(result.lines[0], /^FAILED to read the schedule table .*: GitHub answered 404$/);
  assert.deepEqual(seen.map((request) => request.url), [TABLE_URL, `https://hc-ping.com/key-1/${CHECK}/1`]);
}));

test("a bad line in the table is a failure on every tick; the good lines still start", quiet(async () => {
  const table = { jobs: [...TABLE.jobs, { workflow: "archive.yml", group: "news", cron: "50 */0 * * *" }] };
  const { fetcher, seen } = github({ table });
  const result = await tick(at("2026-12-16T04:15:00Z"), { GITHUB_TOKEN: "token-1" }, fetcher);

  assert.equal(result.failed, true);
  assert.deepEqual(result.lines, ["FAILED to read the line for archive.yml news: cannot read the cron field '*/0'",
                                  "started archive.yml orbital"]);
  assert.equal(seen.filter((request) => request.method === "POST").length, 1);
}));

test("a fresh engine starts nothing and reads only through the service binding", quiet(async () => {
  const { fetcher, seen } = github();
  const ALMANAC = almanac({ status: 200 });
  const result = await tick(at("2026-12-17T05:05:00Z"), { ALMANAC, GITHUB_TOKEN: "token-1", HEALTHCHECKS_PING_KEY: "key-1" }, fetcher);
  assert.deepEqual(result, { lines: [], failed: false });
  assert.deepEqual(ALMANAC.seen, ["https://almanac/v1/snapshot/latest"]);
  assert.deepEqual(seen.map((request) => request.url), [TABLE_URL]);
}));

test("the first tick past cadence plus grace restarts once, the next tick does not", quiet(async () => {
  const { fetcher, seen } = github();
  const ALMANAC = almanac({ status: 200 });   // 30 hours expires at 06:01; first tick is 06:05.
  const env = { ALMANAC, GITHUB_TOKEN: "token-1", HEALTHCHECKS_PING_KEY: "key-1" };
  const first = await tick(at("2026-12-17T06:05:00Z"), env, fetcher);
  assert.deepEqual(first, { lines: ["re-started almanac-status.yml: status last wrote 2026-12-16T00:01:00Z"], failed: false });
  const start = seen.find((request) => request.url.includes("/dispatches"));
  assert.ok(start.url.endsWith("/almanac-status.yml/dispatches"));
  assert.equal(start.headers.Authorization, "Bearer token-1");
  assert.deepEqual(JSON.parse(start.body), { ref: "main" });
  assert.equal(seen.at(-1).url, `https://hc-ping.com/key-1/${CHECK}/0`);
  assert.match(seen.at(-1).body, /re-started almanac-status.yml: status last wrote/);
  const second = await tick(at("2026-12-17T06:10:00Z"), env, fetcher);
  assert.deepEqual(second, { lines: [], failed: false });
  assert.equal(seen.filter((request) => request.url.includes("/dispatches")).length, 1);
}));

test("due jobs start before the watchdog reads the pointer", quiet(async () => {
  const { fetcher, seen } = github();
  const ALMANAC = { fetch: async () => {
    assert.ok(seen.some((request) => request.url.endsWith("/rinex-check.yml/dispatches")));
    return new Response(JSON.stringify({ as_of: { status: "2026-12-16T00:00:00Z" } }));
  } };
  await tick(at("2026-12-17T06:00:00Z"), { ALMANAC, GITHUB_TOKEN: "token-1" }, fetcher);
}));

test("continued silence is logged only on the hour, without another restart or failure alert", quiet(async () => {
  const { fetcher, seen } = github();
  const env = { ALMANAC: almanac({ status: 200 }), GITHUB_TOKEN: "token-1", HEALTHCHECKS_PING_KEY: "key-1" };
  assert.deepEqual(await tick(at("2026-12-17T07:00:00Z"), env, fetcher), {
    lines: ["status silent since 2026-12-16T00:01:00Z"], failed: false,
  });
  assert.equal(seen.at(-1).url, `https://hc-ping.com/key-1/${CHECK}/0`);
  assert.match(seen.at(-1).body, /status silent since 2026-12-16T00:01:00Z/);
  assert.deepEqual(await tick(at("2026-12-17T07:05:00Z"), env, fetcher), { lines: [], failed: false });
  assert.equal(seen.filter((request) => request.url.includes("/dispatches")).length, 0);
}));

test("a null time has no restart deadline and is reported on the hour", quiet(async () => {
  const { fetcher, seen } = github();
  const env = { ALMANAC: almanac({ status: 200, pointer: { as_of: { status: null } } }), GITHUB_TOKEN: "token-1" };
  assert.deepEqual(await tick(at("2026-12-17T07:00:00Z"), env, fetcher), { lines: ["status silent since null"], failed: false });
  assert.deepEqual(await tick(at("2026-12-17T07:05:00Z"), env, fetcher), { lines: [], failed: false });
  assert.equal(seen.filter((request) => request.url.includes("/dispatches")).length, 0);
}));

test("the requested strict boundary excludes the deadline and a tick five minutes past it", quiet(async () => {
  const { fetcher, seen } = github({ table: { jobs: [], watch: TABLE.watch } });
  const env = { ALMANAC: almanac({ status: 200, pointer: { as_of: { status: "2026-12-16T00:00:00Z" } } }), GITHUB_TOKEN: "token-1" };
  for (const time of ["2026-12-17T06:00:00Z", "2026-12-17T06:05:00Z"]) {
    assert.deepEqual(await tick(at(time), env, fetcher), { lines: [], failed: false });
  }
  assert.equal(seen.filter((request) => request.url.includes("/dispatches")).length, 0);
}));

for (const options of [{ status: 503 }, { error: new Error("binding unavailable") },
                       { status: 200, pointer: {} }, { status: 200, pointer: { as_of: { status: "broken" } } }]) {
  test(`an unreadable pointer fails and pings /1 (${JSON.stringify(options)})`, quiet(async () => {
    const { fetcher, seen } = github();
    const result = await tick(at("2026-12-17T06:05:00Z"), { ALMANAC: almanac(options), HEALTHCHECKS_PING_KEY: "key-1" }, fetcher);
    assert.equal(result.failed, true);
    assert.match(result.lines[0], /^FAILED to read the Almanac pointer: /);
    assert.equal(seen.at(-1).url, `https://hc-ping.com/key-1/${CHECK}/1`);
    assert.ok(seen.at(-1).body.includes(result.lines[0]));
    assert.equal(seen.filter((request) => request.url.includes("/dispatches")).length, 0);
  }));
}

test("a 404 pointer is quiet even on the hour and starts nothing", quiet(async () => {
  const { fetcher, seen } = github();
  const result = await tick(at("2026-12-17T07:00:00Z"), { ALMANAC: almanac(), HEALTHCHECKS_PING_KEY: "key-1" }, fetcher);
  assert.deepEqual(result, { lines: [], failed: false });
  assert.deepEqual(seen.map((request) => request.url), [TABLE_URL]);
}));

test("a refused restart is logged in the clock's failure ping", quiet(async () => {
  const { fetcher, seen } = github({ dispatch: 401 });
  const result = await tick(at("2026-12-17T06:05:00Z"), {
    ALMANAC: almanac({ status: 200 }), GITHUB_TOKEN: "old", HEALTHCHECKS_PING_KEY: "key-1",
  }, fetcher);
  assert.equal(result.failed, true);
  assert.match(result.lines[0], /^FAILED to re-start almanac-status.yml: .*GitHub answered 401/);
  assert.equal(seen.at(-1).url, `https://hc-ping.com/key-1/${CHECK}/1`);
  assert.ok(seen.at(-1).body.includes(result.lines[0]));
}));
