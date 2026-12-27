// The clock's matching, starting, logging and pinging, with a stand-in for GitHub and Healthchecks.io.
// Run: node --test cloudflare/clock/
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { test } from "node:test";
import { CHECK, NOTHING_PUBLISHED, TABLE_URL, matches, tick as workerTick } from "./worker.js";

const TABLE = JSON.parse(readFileSync(new URL("../../evidence/schedule.json", import.meta.url), "utf8"));
const at = (text) => new Date(text);

// A published file was sent far in the future unless a case says otherwise, as a branch's newest commit below.
const SENT = [{ name: "broadcast_live", day: null, made_at: "2026-12-31T00:00:00Z" }];
function almanac({ status = 404, pointer = { as_of: { status: "2026-12-16T00:01:00Z" } }, error, files = SENT } = {}) {
  const seen = [];
  return {
    seen,
    async fetch(url) {
      if (url === "https://almanac/v1/files") return new Response(JSON.stringify({ files }), { status: files ? 200 : 404 });
      seen.push(url);
      if (error) throw error;
      const body = status === 404 ? { error: "not_found", problem: NOTHING_PUBLISHED }   // the scores are never late by default
        : pointer.as_of && !Array.isArray(pointer.as_of) ? { ...pointer, as_of: { registry: "2026-12-31T00:00:00Z", ...pointer.as_of } } : pointer;
      return new Response(JSON.stringify(body), { status });
    },
  };
}

// Old clock cases have no published pointer; watchdog cases supply their own binding below.
const tick = (at, env, fetcher) => workerTick(at, { ALMANAC: almanac(), ...env }, fetcher);

// Answers the table, then whatever `dispatch` says for each start; records every request.
// A branch's newest commit is far in the future unless a case says otherwise: a branch engine is never late by default.
const FRESH = "2026-12-31T00:00:00Z";
function github({ table = TABLE, tableStatus = 200, dispatch = 204, runs = () => [], branches = () => FRESH } = {}) {
  const seen = [];
  const fetcher = async (url, options = {}) => {
    seen.push({ url, method: options.method ?? "GET", headers: options.headers ?? {}, body: options.body });
    if (url === TABLE_URL) return new Response(JSON.stringify(table), { status: tableStatus });
    if (url.includes("/runs?")) {   // GitHub's record of runs: the titles the case says, plus every start it saw since
      const workflow = url.split("/workflows/")[1].split("/")[0];
      const said = runs(url);
      const titles = [...(typeof said === "number" ? Array(said).fill("a run") : said),
        ...seen.filter((request) => request.url.endsWith(`/${workflow}/dispatches`))
          .map((request) => `Archive sources: ${JSON.parse(request.body).inputs?.group ?? "all"}`)];
      return new Response(JSON.stringify({ total_count: titles.length, workflow_runs: titles.map((display_title) => ({ display_title })) }));
    }
    if (url.includes("/branches/")) {   // a branch's newest commit, as GitHub's branch API answers it
      const date = branches(decodeURIComponent(url.split("/branches/")[1]));
      if (typeof date === "number") return new Response("Branch not found", { status: date });
      return new Response(JSON.stringify({ name: "b", commit: { sha: "abc", commit: { committer: { date } } } }));
    }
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
  assert.deepEqual(TABLE.watch.map((row) => [row.engine, row.branch ?? row.file ?? null]),
    [["status", null], ["registry", null], ["coverage", "coverage-data"], ["uere", "uere-data"], ["news", "news-data"], ["orbit checks", "orbit-checks"],
      ["broadcast health", "broadcast_live"]]);
  for (const row of TABLE.watch) {
    const path = new URL(`../../.github/workflows/${row.workflow}`, import.meta.url);
    assert.ok(existsSync(path), `${row.workflow} does not exist`);
    const workflow = readFileSync(path, "utf8");
    assert.match(workflow, /workflow_dispatch:/);
    assert.ok(row.cadence_hours > 0 && row.grace_hours >= 0 && row.why);
    if (row.group) {   // the Worker tells this group's runs by their title (worker.js ranSince)
      assert.match(workflow, /^run-name: "Archive sources: \$\{\{ inputs\.group \|\| 'all' \}\}"$/m);
      assert.match(workflow, new RegExp(`options: \\[[^\\]]*\\b${row.group}\\b`));
    }
    if (row.branch) assert.match(workflow, new RegExp(`\\b${row.branch}\\b`), `${row.workflow} never writes ${row.branch}`);
  }
});

test("news counts as late when the News page says it is", async () => {
  const { NEWS_LATE_HOURS } = { NEWS_LATE_HOURS: Number(readFileSync(new URL("../../evidence/news_settings.py", import.meta.url), "utf8")
    .match(/^NEWS_LATE_HOURS = (\d+)/m)[1]) };
  const news = TABLE.watch.find((row) => row.engine === "news");
  assert.equal(news.cadence_hours + news.grace_hours, NEWS_LATE_HOURS);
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
  const result = await tick(at("2026-12-16T04:20:00Z"), { GITHUB_TOKEN: "token-1", HEALTHCHECKS_PING_KEY: "key-1" }, fetcher);

  assert.deepEqual(result, { lines: [], failed: false });
  assert.deepEqual(seen.map((request) => request.url).filter((url) => !url.includes("/branches/")), [TABLE_URL]);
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

  assert.equal(result.failed, true);
  assert.equal(result.lines[0], "FAILED to start archive.yml orbital: the GITHUB_TOKEN secret is not set");
  assert.deepEqual(result.lines.slice(1), ["coverage", "uere", "news", "orbit checks"]
    .map((engine) => `FAILED to watch ${engine}: the GITHUB_TOKEN secret is not set`));
  assert.deepEqual(seen.map((request) => request.url), [TABLE_URL]);   // nothing sent to GitHub's API, and no key, so no ping
}));

test("a table that cannot be read is a failure, pinged, and starts nothing", quiet(async () => {
  const { fetcher, seen } = github({ tableStatus: 404 });
  const result = await tick(at("2026-12-16T04:15:00Z"), { GITHUB_TOKEN: "token-1", HEALTHCHECKS_PING_KEY: "key-1" }, fetcher);

  assert.equal(result.failed, true);
  assert.match(result.lines[0], /^FAILED to read the schedule table .*: GitHub answered 404$/);
  assert.deepEqual(seen.map((request) => request.url), [TABLE_URL, `https://hc-ping.com/key-1/${CHECK}/1`]);   // no table, no watch list
}));

test("a bad line in the table is a failure on every tick; the good lines still start", quiet(async () => {
  const table = { ...TABLE, jobs: [...TABLE.jobs, { workflow: "archive.yml", group: "news", cron: "50 */0 * * *" }] };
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
  assert.deepEqual(seen.map((request) => request.url).filter((url) => !url.includes("/branches/")), [TABLE_URL]);
}));

test("past cadence plus grace the engine is restarted once, even when the deadline falls on a tick", quiet(async () => {
  const { fetcher, seen } = github();
  const ALMANAC = almanac({ status: 200, pointer: { as_of: { status: "2026-12-16T00:00:00Z" } } });   // deadline 06:00, on a tick
  const env = { ALMANAC, GITHUB_TOKEN: "token-1", HEALTHCHECKS_PING_KEY: "key-1" };
  const onTime = await tick(at("2026-12-17T06:00:00Z"), env, fetcher);   // the deadline itself: not late yet
  assert.ok(!onTime.lines.some((line) => line.startsWith("re-started")), onTime.lines.join("; "));
  const first = await tick(at("2026-12-17T06:05:00Z"), env, fetcher);
  assert.deepEqual(first, { lines: ["re-started almanac-status.yml: status last wrote 2026-12-16T00:00:00Z"], failed: false });
  const start = seen.find((request) => request.url.endsWith("/almanac-status.yml/dispatches"));
  assert.deepEqual(JSON.parse(start.body), { ref: "main" });
  const asked = seen.find((request) => request.url.includes("/runs?"));
  assert.match(decodeURIComponent(asked.url), /created=>=2026-12-17T06:00:00Z/);
  for (const minute of ["10", "15", "55"]) {
    const later = await tick(at(`2026-12-17T06:${minute}:00Z`), env, fetcher);   // other jobs may start; no restart
    assert.ok(!later.lines.some((line) => line.startsWith("re-started")) && !later.failed, later.lines.join("; "));
  }
  assert.equal(seen.filter((request) => request.url.endsWith("/almanac-status.yml/dispatches")).length, 1);
}));

test("a restart lost on its tick is made on the next one: one missed tick never loses it", quiet(async () => {
  const { fetcher, seen } = github({ dispatch: 502 });
  const env = { ALMANAC: almanac({ status: 200, pointer: { as_of: { status: "2026-12-16T00:00:00Z" } } }), GITHUB_TOKEN: "token-1" };
  const lost = await tick(at("2026-12-17T06:05:00Z"), env, fetcher);
  assert.equal(lost.failed, true);
  assert.match(lost.lines[0], /^FAILED to watch status: GitHub answered 502/);
  const { fetcher: working } = github();
  const next = await tick(at("2026-12-17T06:10:00Z"), env, working);
  assert.deepEqual(next.lines, ["started live-files.yml", "re-started almanac-status.yml: status last wrote 2026-12-16T00:00:00Z"]);
}));

test("an engine that already ran since its deadline is not restarted", quiet(async () => {
  const { fetcher, seen } = github({ runs: () => 1 });
  const env = { ALMANAC: almanac({ status: 200, pointer: { as_of: { status: "2026-12-16T00:00:00Z" } } }), GITHUB_TOKEN: "token-1" };
  assert.deepEqual(await tick(at("2026-12-17T06:05:00Z"), env, fetcher), { lines: [], failed: false });
  assert.equal(seen.filter((request) => request.url.includes("/dispatches")).length, 0);
}));

test("due jobs start before the watchdog reads the pointer", quiet(async () => {
  const { fetcher, seen } = github();
  const order = [];
  const ALMANAC = { fetch: async (url) => {
    if (url.endsWith("/v1/files")) return new Response(JSON.stringify({ files: SENT }));
    order.push(seen.some((request) => request.url.endsWith("/rinex-check.yml/dispatches")) ? "pointer after start" : "pointer first");
    return new Response(JSON.stringify({ as_of: { status: "2026-12-16T00:00:00Z", registry: FRESH } }));
  } };
  const result = await tick(at("2026-12-17T06:00:00Z"), { ALMANAC, GITHUB_TOKEN: "token-1" }, fetcher);
  assert.deepEqual(order, ["pointer after start"]);
  assert.equal(result.failed, false);
}));

test("the runs query names whole seconds, as GitHub's date filter documents", quiet(async () => {
  const { fetcher, seen } = github();
  await tick(at("2026-12-17T06:05:00Z"), { ALMANAC: almanac({ status: 200, pointer: { as_of: { status: "2026-12-16T00:00:00Z" } } }), GITHUB_TOKEN: "t" }, fetcher);
  assert.match(decodeURIComponent(seen.find((request) => request.url.includes("/runs?")).url), /created=>=2026-12-17T06:00:00Z$/);
}));

test("a watch row naming an engine the Almanac does not report is a failure, not silence", quiet(async () => {
  const table = { ...TABLE, watch: [{ engine: "statuss", workflow: "almanac-status.yml", cadence_hours: 24, grace_hours: 6 }] };
  const { fetcher } = github({ table });
  const result = await tick(at("2026-12-17T06:05:00Z"), { ALMANAC: almanac({ status: 200 }), GITHUB_TOKEN: "t" }, fetcher);
  assert.equal(result.failed, true);
  assert.match(result.lines.join("\n"), /FAILED to watch statuss: the Almanac reports no such engine/);
}));

test("after the restart hour, silence is a line once a day, never another restart", quiet(async () => {
  const { fetcher, seen } = github();
  const env = { ALMANAC: almanac({ status: 200, pointer: { as_of: { status: "2026-12-15T00:00:00Z" } } }), GITHUB_TOKEN: "token-1" };
  assert.deepEqual((await tick(at("2026-12-17T00:00:00Z"), env, fetcher)).lines, ["status silent since 2026-12-15T00:00:00Z"]);
  assert.deepEqual((await tick(at("2026-12-17T01:00:00Z"), env, fetcher)).lines, []);
  assert.equal(seen.filter((request) => request.url.includes("/dispatches") || request.url.includes("/runs?")).length, 0);
}));

test("an engine that has never written has no silence to measure", quiet(async () => {
  const { fetcher } = github();
  const env = { ALMANAC: almanac({ status: 200, pointer: { as_of: { status: null } } }), GITHUB_TOKEN: "token-1" };
  assert.deepEqual(await tick(at("2026-12-17T00:00:00Z"), env, fetcher), { lines: [], failed: false });
}));

test("only the Almanac's own 'nothing published' is quiet; any other 404 is a failure", quiet(async () => {
  const { fetcher } = github();
  assert.deepEqual(await tick(at("2026-12-17T07:00:00Z"), { ALMANAC: almanac(), GITHUB_TOKEN: "token-1" }, fetcher), { lines: [], failed: false });
  const wrongRoute = { fetch: async () => new Response("Not Found", { status: 404 }) };
  const result = await tick(at("2026-12-17T07:00:00Z"), { ALMANAC: wrongRoute, GITHUB_TOKEN: "token-1" }, fetcher);
  assert.equal(result.failed, true);
  assert.match(result.lines[0], /^FAILED to read the Almanac pointer: Almanac answered 404/);
}));

test("one bad watch row is reported and the others are still watched", quiet(async () => {
  const table = { ...TABLE, watch: [{ engine: "news", workflow: "archive.yml" }, ...TABLE.watch] };
  const { fetcher } = github({ table });
  const env = { ALMANAC: almanac({ status: 200, pointer: { as_of: { news: "2026-12-16T00:00:00Z", status: "2026-12-16T00:00:00Z" } } }),
    GITHUB_TOKEN: "token-1" };
  const result = await tick(at("2026-12-17T06:05:00Z"), env, fetcher);
  assert.equal(result.failed, true);
  assert.match(result.lines.join("\n"), /FAILED to watch news: its watch row needs workflow, cadence_hours above 0 and grace_hours of 0 or more/);
  assert.match(result.lines.join("\n"), /re-started almanac-status.yml/);
}));

test("an unreadable pointer is a failure in the clock's ping", quiet(async () => {
  const { fetcher, seen } = github();
  const env = { ALMANAC: almanac({ error: new Error("binding down") }), GITHUB_TOKEN: "token-1", HEALTHCHECKS_PING_KEY: "key-1" };
  const result = await tick(at("2026-12-17T06:05:00Z"), env, fetcher);
  assert.deepEqual(result, { lines: ["FAILED to read the Almanac pointer: binding down"], failed: true });
  assert.equal(seen.at(-1).url, `https://hc-ping.com/key-1/${CHECK}/1`);
}));


test("a schedule table with no watch list, or a pointer whose as_of is a list, is a failure, never quiet", quiet(async () => {
  const { jobs } = TABLE;
  const { fetcher } = github({ table: { jobs } });
  const noWatch = await tick(at("2026-12-17T06:05:00Z"), { ALMANAC: almanac({ status: 200 }), GITHUB_TOKEN: "t" }, fetcher);
  assert.equal(noWatch.failed, true);
  assert.match(noWatch.lines.join("\n"), /watch list: it is not a list/);
  const { fetcher: real } = github();
  const listed = await tick(at("2026-12-17T06:05:00Z"), { ALMANAC: almanac({ status: 200, pointer: { as_of: [] } }), GITHUB_TOKEN: "t" }, real);
  assert.equal(listed.failed, true);
  assert.match(listed.lines.join("\n"), /FAILED to read the Almanac pointer/);
}));

test("a negative grace never brings a restart forward", quiet(async () => {
  const table = { ...TABLE, watch: [{ engine: "status", workflow: "almanac-status.yml", cadence_hours: 24, grace_hours: -1 }] };
  const { fetcher, seen } = github({ table });
  const result = await tick(at("2026-12-16T23:05:00Z"), { ALMANAC: almanac({ status: 200, pointer: { as_of: { status: "2026-12-16T00:00:00Z" } } }), GITHUB_TOKEN: "t" }, fetcher);
  assert.equal(result.failed, true);
  assert.equal(seen.filter((request) => request.url.endsWith("/almanac-status.yml/dispatches")).length, 0);
}));

test("a null grace is refused like a missing one, never taken as 0", quiet(async () => {
  const table = { ...TABLE, watch: [{ engine: "status", workflow: "almanac-status.yml", cadence_hours: 24, grace_hours: null }] };
  const { fetcher, seen } = github({ table });
  const result = await tick(at("2026-12-17T01:05:00Z"), { ALMANAC: almanac({ status: 200, pointer: { as_of: { status: "2026-12-16T00:00:00Z" } } }), GITHUB_TOKEN: "t" }, fetcher);
  assert.equal(result.failed, true);
  assert.equal(seen.filter((request) => request.url.endsWith("/almanac-status.yml/dispatches")).length, 0);
}));

// ---- Engines that publish on their own branch (evidence/schedule.json watch rows with "branch").
const BRANCH_API = "https://api.github.com/repos/Open-GNSS/GNSS-Constellation-Health-Monitoring-System/branches/";
const fresh = () => almanac({ status: 200, pointer: { as_of: { status: "2026-12-30T00:00:00Z" } } });

test("a branch engine's last write is its branch's newest commit, read with the token", quiet(async () => {
  const { fetcher, seen } = github();
  const result = await tick(at("2026-12-17T05:05:00Z"), { ALMANAC: fresh(), GITHUB_TOKEN: "token-1" }, fetcher);
  assert.deepEqual(result, { lines: [], failed: false });
  const reads = seen.filter((request) => request.url.includes("/branches/"));
  assert.deepEqual(reads.map((request) => request.url),
    ["coverage-data", "uere-data", "news-data", "orbit-checks"].map((branch) => BRANCH_API + branch));
  assert.ok(reads.every((request) => request.headers.Authorization === "Bearer token-1" && request.headers["User-Agent"]));
}));

test("a late news branch restarts the news group once, on main, with its group", quiet(async () => {
  const { fetcher, seen } = github({ branches: (name) => (name === "news-data" ? "2026-12-17T00:00:00Z" : FRESH) });
  const env = { ALMANAC: fresh(), GITHUB_TOKEN: "token-1" };   // news: 3 + 4 h, deadline 07:00
  assert.deepEqual((await tick(at("2026-12-17T07:00:00Z"), env, fetcher)).lines, []);
  assert.deepEqual(await tick(at("2026-12-17T07:05:00Z"), env, fetcher),
    { lines: ["re-started archive.yml news: news last wrote 2026-12-17T00:00:00Z"], failed: false });
  const start = seen.find((request) => request.url.endsWith("/archive.yml/dispatches"));
  assert.deepEqual(JSON.parse(start.body), { ref: "main", inputs: { group: "news" } });
  assert.match(decodeURIComponent(seen.find((request) => request.url.includes("/runs?")).url), /per_page=100&created=>=2026-12-17T07:00:00Z$/);
  for (const minute of ["30", "35", "50"]) {   // the restart's own run (titled ': news') stops another
    assert.deepEqual((await tick(at(`2026-12-17T07:${minute}:00Z`), env, fetcher)).lines, []);
  }
  assert.equal(seen.filter((request) => request.url.endsWith("/archive.yml/dispatches")).length, 1);
}));

test("another archive group's run since the deadline is not a news run; a news run is", quiet(async () => {
  const late = (name) => (name === "news-data" ? "2026-12-17T00:00:00Z" : FRESH);
  const others = github({ branches: late, runs: () => ["Archive sources: orbital", "Archive sources", "Archive sources: newsx"] });
  const env = { ALMANAC: fresh(), GITHUB_TOKEN: "token-1" };
  assert.deepEqual((await tick(at("2026-12-17T07:05:00Z"), env, others.fetcher)).lines,
    ["re-started archive.yml news: news last wrote 2026-12-17T00:00:00Z"]);
  const ran = github({ branches: late, runs: () => ["Archive sources: news"] });
  assert.deepEqual((await tick(at("2026-12-17T07:05:00Z"), env, ran.fetcher)).lines, []);
  assert.equal(ran.seen.filter((request) => request.method === "POST").length, 0);
}));

test("a restart is not sent when this tick has just started the same job on its schedule", quiet(async () => {
  // news due at 06:50 (cron '50 */3'); news-data last changed 23:45, so 06:45 is its deadline and 06:50 is in the hour
  const { fetcher, seen } = github({ branches: (name) => (name === "news-data" ? "2026-12-16T23:45:00Z" : FRESH) });
  const result = await tick(at("2026-12-17T06:50:00Z"), { ALMANAC: fresh(), GITHUB_TOKEN: "token-1" }, fetcher);
  assert.deepEqual(result, { lines: ["started archive.yml news"], failed: false });
  assert.equal(seen.filter((request) => request.url.endsWith("/archive.yml/dispatches")).length, 1);
}));

test("branch engines are watched even when the Almanac has published nothing or cannot be read", quiet(async () => {
  const late = (name) => (name === "coverage-data" ? "2026-12-16T07:21:00Z" : FRESH);   // the 07:20 run; 16.25 + 2 h: deadline 17 Dec 01:36 (the 23:35 run missed)
  const nothing = github({ branches: late });
  assert.deepEqual((await tick(at("2026-12-17T01:45:00Z"), { ALMANAC: almanac(), GITHUB_TOKEN: "t" }, nothing.fetcher)).lines,
    ["re-started coverage-map.yml: coverage last wrote 2026-12-16T07:21:00Z"]);
  const down = github({ branches: late });
  const result = await tick(at("2026-12-17T01:45:00Z"), { ALMANAC: almanac({ error: new Error("binding down") }), GITHUB_TOKEN: "t" }, down.fetcher);
  assert.deepEqual(result.lines, ["FAILED to read the Almanac pointer: binding down",
                                  "re-started coverage-map.yml: coverage last wrote 2026-12-16T07:21:00Z"]);
}));

test("a branch GitHub cannot show, or a commit with no date, is a failure; the other rows are still watched", quiet(async () => {
  const { fetcher } = github({ branches: (name) => (name === "uere-data" ? 404 : name === "orbit-checks" ? null
    : name === "coverage-data" ? "2026-12-16T07:21:00Z" : FRESH) });
  const result = await tick(at("2026-12-17T01:45:00Z"), { ALMANAC: fresh(), GITHUB_TOKEN: "t" }, fetcher);
  assert.equal(result.failed, true);
  assert.deepEqual(result.lines, [
    "re-started coverage-map.yml: coverage last wrote 2026-12-16T07:21:00Z",
    "FAILED to watch uere: GitHub answered 404 when asked for branch uere-data",
    "FAILED to watch orbit checks: branch orbit-checks shows no commit time",
  ]);
}));

test("a late branch engine past its hour gets the daily silence line, never another restart", quiet(async () => {
  const { fetcher, seen } = github({ branches: (name) => (name === "orbit-checks" ? "2026-12-15T06:02:00Z" : FRESH) });
  const env = { ALMANAC: fresh(), GITHUB_TOKEN: "t" };
  assert.deepEqual((await tick(at("2026-12-17T00:00:00Z"), env, fetcher)).lines, ["orbit checks silent since 2026-12-15T06:02:00Z"]);
  assert.equal(seen.filter((request) => request.url.includes("/runs?") || request.method === "POST").length, 0);
}));

test("a 403 on a branch names the permission the token lacks", quiet(async () => {
  const { fetcher } = github({ branches: (name) => (name === "coverage-data" ? 403 : FRESH) });
  const result = await tick(at("2026-12-17T03:45:00Z"), { ALMANAC: fresh(), GITHUB_TOKEN: "t" }, fetcher);
  assert.deepEqual(result, { lines: ["FAILED to watch coverage: GitHub answered 403 when asked for branch coverage-data "
    + "(the token needs Contents: read, docs/infrastructure.md)"], failed: true });
}));

test("a branch row's branch must be a name", quiet(async () => {
  const table = { ...TABLE, watch: [{ engine: "coverage", branch: 7, workflow: "coverage-map.yml", cadence_hours: 24, grace_hours: 3 }] };
  const { fetcher, seen } = github({ table });
  const result = await tick(at("2026-12-17T03:45:00Z"), { ALMANAC: fresh(), GITHUB_TOKEN: "t" }, fetcher);
  assert.equal(result.failed, true);
  assert.match(result.lines.join("\n"), /FAILED to watch coverage: its branch must be a branch name/);
  assert.equal(seen.filter((request) => request.url.includes("/branches/")).length, 0);
}));

test("a RINEX check run that failed (no orbit-checks commit for 12 h) is restarted before the next scheduled one", quiet(async () => {
  // 06:02 run published; the 14:00 run failed; deadline 18:02, the next scheduled run is 22:00
  const { fetcher, seen } = github({ branches: (name) => (name === "orbit-checks" ? "2026-12-17T06:02:00Z" : FRESH) });
  const env = { ALMANAC: fresh(), GITHUB_TOKEN: "t" };
  assert.deepEqual((await tick(at("2026-12-17T18:00:00Z"), env, fetcher)).lines, []);
  assert.deepEqual((await tick(at("2026-12-17T18:05:00Z"), env, fetcher)).lines,
    ["re-started rinex-check.yml: orbit checks last wrote 2026-12-17T06:02:00Z"]);
  assert.deepEqual(JSON.parse(seen.find((request) => request.url.endsWith("/rinex-check.yml/dispatches")).body), { ref: "main" });
}));

test("a file's last write is when it was last sent; its silence, past the restart, fails the clock's check for three ticks and then daily", quiet(async () => {
  const { fetcher, seen } = github();
  const files = [{ name: "broadcast_live", made_at: "2026-12-17T10:00:00Z" }, { name: "broadcast_live", made_at: "2026-12-17T10:10:00Z" },
    { name: "orbit_gap", made_at: "2026-12-17T23:00:00Z" }];
  const env = { ALMANAC: almanac({ status: 200, pointer: { as_of: { status: FRESH } }, files }), GITHUB_TOKEN: "t" };
  const report = async (time) => { const { lines, failed } = await tick(at(time), env, fetcher); return [failed, ...lines]; };
  assert.deepEqual(await report("2026-12-17T12:25:00Z"), [false, "started live-files.yml"]);   // 10:10 + 2 h 15 min
  assert.deepEqual(await report("2026-12-17T12:30:00Z"), [false]);   // that run is on GitHub's record: no restart
  assert.deepEqual(await report("2026-12-17T13:30:00Z"), [true, "FAILED to watch broadcast health: silent since 2026-12-17T10:10:00Z"]);
  assert.equal((await report("2026-12-17T13:35:00Z"))[0], true);   // on three ticks, one alert: a lost tick loses no alarm
  assert.deepEqual(await report("2026-12-17T13:45:00Z"), [false]);
  assert.deepEqual(await report("2026-12-18T00:00:00Z"), [true, "FAILED to watch broadcast health: silent since 2026-12-17T10:10:00Z"]);
  assert.equal(seen.filter((request) => request.url.includes("/dispatches")).length, 1);
}));

// Every 5-minute tick from one time to another, as Cloudflare runs them: when the scores were restarted, and when Healthchecks.io
// was told of a failure. `last` gives the newest write under the scores' name at a tick.
async function scoresWatched(from, to, last) {
  const { fetcher } = github();
  const pointer = { as_of: { status: FRESH } }, restarts = [], alarms = [];
  const env = { ALMANAC: almanac({ status: 200, pointer }), GITHUB_TOKEN: "t", HEALTHCHECKS_PING_KEY: "k" };
  for (let time = at(from); time <= at(to); time = new Date(time.getTime() + 300_000)) {
    const stamp = time.toISOString().slice(8, 16);
    pointer.as_of.registry = last(time.toISOString());
    const { lines } = await tick(time, env, async (url, options) => {
      if (url === `https://hc-ping.com/k/${CHECK}/1`) alarms.push(stamp);
      return fetcher(url, options);
    });
    if (lines.some((line) => line.startsWith("re-started almanac-scores.yml: registry"))) restarts.push(stamp);
  }
  return { restarts, alarms };
}

test("scores no longer stored: restarted once 5 hours after the last, and the clock's check fails an hour later on three ticks, then daily", quiet(async () => {
  assert.deepEqual(await scoresWatched("2026-12-17T10:20:00Z", "2026-12-19T00:05:00Z", () => "2026-12-17T10:18:00Z"),
    { restarts: ["17T15:20"], alarms: ["17T16:20", "17T16:25", "17T16:30", "18T00:00", "19T00:00"] });
}));

test("a registry change, written under the scores' name, moves their deadline to 5 hours after it", quiet(async () => {
  const last = (now) => (now < "2026-12-17T14:10" ? "2026-12-17T10:18:00Z" : "2026-12-17T14:00:00Z");
  assert.deepEqual(await scoresWatched("2026-12-17T10:20:00Z", "2026-12-17T23:55:00Z", last),
    { restarts: ["17T19:05"], alarms: ["17T20:05", "17T20:10", "17T20:15"] });
}));

test("the scores' cadence is the orbit copy's, which starts each run", () => {
  const row = TABLE.watch.find((watched) => watched.engine === "registry");
  const orbital = TABLE.jobs.find((job) => job.workflow === "archive.yml" && job.group === "orbital");
  assert.equal(orbital.cron.split(" ")[1], `*/${row.cadence_hours}`);
});

test("a file the Almanac does not have, or a list it cannot give, is a failure", quiet(async () => {
  for (const [files, words] of [[[], "the Almanac has no file broadcast_live"], [null, "the Almanac answered 404 when asked for its files"]]) {
    const { fetcher } = github();
    assert.deepEqual(await tick(at("2026-12-17T03:45:00Z"), { ALMANAC: almanac({ status: 200, files }), GITHUB_TOKEN: "t" }, fetcher),
      { lines: [`FAILED to watch broadcast health: ${words}`], failed: true });
  }
}));

test("each branch or file row's cadence is its workflow's longest gap between scheduled runs, from the table's own cron lines", () => {
  // A changed schedule must not leave a watch row behind (coverage moved to 23:35 and 07:20 UTC in #371 while its row
  // still said once a day at 00:41). The gap is measured over a week of 5-minute ticks, wrapping round the week.
  for (const row of TABLE.watch.filter((watched) => watched.branch || watched.file)) {
    const lines = TABLE.jobs.filter((job) => job.workflow === row.workflow && (job.group ?? "") === (row.group ?? ""));
    assert.ok(lines.length, `${row.engine}: no schedule line for ${row.workflow} ${row.group ?? ""}`);
    const fires = [];
    for (let minute = 0; minute < 7 * 24 * 60; minute += 5) {
      const tickAt = new Date(Date.UTC(2026, 11, 20) + minute * 60_000);
      if (lines.some((job) => matches(job.cron, tickAt))) fires.push(minute);
    }
    const gaps = fires.map((minute, i) => (fires[(i + 1) % fires.length] - minute + 7 * 24 * 60) % (7 * 24 * 60) || 7 * 24 * 60);
    assert.equal(row.cadence_hours, Math.max(...gaps) / 60, `${row.engine}: cadence_hours is not its longest scheduled gap`);
  }
});
