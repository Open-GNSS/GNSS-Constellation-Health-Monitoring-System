// The clock (issue 42): starts the project's jobs on time. GitHub drops or delays scheduled runs (2 to 15 Dec 2026:
// 25 of 168 orbital runs, 25 of 112 news and 20 of 56 X runs never ran; daily jobs ran 9 to 20 hours late), so the
// jobs have no GitHub schedules any more. Cloudflare runs this Worker every 5 minutes (wrangler.toml). Each time it
// reads the one schedule table, evidence/schedule.json, from main, and starts every job whose line matches that minute
// with GitHub's workflow_dispatch API, on main; an archive.yml job also gets its group.
//
// Every start and every failure is logged (npx wrangler tail, or Workers Logs in the Cloudflare dashboard). When the
// HEALTHCHECKS_PING_KEY secret is set, each tick with a start, silence report or failure pings the Healthchecks.io check
// "clock": /0 when every start worked, /1 when anything failed, with the log lines as the body. Healthchecks.io then
// emails on a failure, or when no tick has reported for the check's period plus grace time.
// After due jobs, the Almanac pointer is read over its service binding, and each watch row with a branch reads that
// branch's newest commit from GitHub, each with a file when the Almanac's list says it was last sent. A silent engine is
// restarted once in the hour after its deadline (see tick), then gets one silence line a day at 00:00 UTC; each engine's own
// Healthchecks check alerts. A file, or a row with "own_check": false, has none: its silence fails this one.
// Subrequests per tick (Workers Free allows 50): 1 table, 1 per due job, 1 pointer, 1 list of files, 1 per branch row, per watched
// engine in its hour 1 runs query and at most 1 restart, 1 ping: about 20 at most with today's table.

export const REPOSITORY = "Open-GNSS/GNSS-Constellation-Health-Monitoring-System";
export const TABLE_URL = `https://raw.githubusercontent.com/${REPOSITORY}/main/evidence/schedule.json`;
export const CHECK = "clock";
const DISPATCHES = (workflow) => `https://api.github.com/repos/${REPOSITORY}/actions/workflows/${workflow}/dispatches`;

// The numbers one cron field allows: '*', 'n', 'a-b', any of these '/step', and lists of them (as evidence/jobs.py).
function allowed(field, low, high) {
  const values = new Set();
  for (const part of field.split(",")) {
    const [span, step] = part.split("/");
    let [first, last] = span === "*" ? [low, high] : span.includes("-") ? span.split("-").map(Number) : [Number(span), Number(span)];
    if (step && span !== "*" && !span.includes("-")) last = high;   // 'n/step': from n to the end
    const by = Number(step ?? 1);
    if (!Number.isInteger(first) || !Number.isInteger(last) || !Number.isInteger(by) || by < 1) {
      throw new Error(`cannot read the cron field '${field}'`);
    }
    for (let value = first; value <= last; value += by) values.add(value);
  }
  return values;
}

const RANGES = [[0, 59], [0, 23], [1, 31], [1, 12], [0, 6]];

// Whether a cron line (UTC) names this minute. A day of month and a weekday both given are both required (cron itself
// takes either); no line in the table gives both.
export function matches(cron, at) {
  const fields = cron.trim().split(/\s+/);
  if (fields.length !== 5) throw new Error(`'${cron}' is not a five-field cron line`);
  const [minute, hour, day, month, weekday] = fields.map((field, i) => allowed(field, ...RANGES[i]));   // all read, so a bad field always shows
  return minute.has(at.getUTCMinutes()) && hour.has(at.getUTCHours()) && day.has(at.getUTCDate())
    && month.has(at.getUTCMonth() + 1) && weekday.has(at.getUTCDay());
}

export const NOTHING_PUBLISHED = "no snapshot has been published yet";   // the Almanac's words (cloudflare/almanac/reads.js)
export const RESTART_WINDOW_MS = 60 * 60_000;
const TICK_MS = 5 * 60_000;   // wrangler.toml's cron

const reading = (token) => ({ headers: { Authorization: `Bearer ${token}`, Accept: "application/vnd.github+json",
  "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "opengnss-clock" } });

// Whether GitHub holds a run of this workflow created at or after `since` (on any branch, by any trigger). For a job
// with a group only a run of that group counts: archive.yml's run-name is "Archive sources: <group>". An hour holds
// far fewer than 100 runs.
async function ranSince(job, since, token, fetcher) {
  const url = `https://api.github.com/repos/${REPOSITORY}/actions/workflows/${job.workflow}/runs?per_page=${job.group ? 100 : 1}&created=${encodeURIComponent(">=" + since.toISOString().replace(/\.\d{3}Z$/, "Z"))}`;
  const response = await fetcher(url, reading(token));
  if (!response.ok) throw new Error(`GitHub answered ${response.status} when asked for ${job.workflow}'s runs`);
  const body = await response.json();
  if (!job.group) return body.total_count > 0;
  return (body.workflow_runs ?? []).some((run) => String(run.display_title).endsWith(`: ${job.group}`));
}

// When a branch last changed: its newest commit's committer time (the branch API carries no file list).
async function lastCommit(branch, token, fetcher) {
  const response = await fetcher(`https://api.github.com/repos/${REPOSITORY}/branches/${encodeURIComponent(branch)}`, reading(token));
  if (!response.ok) {
    const hint = response.status === 403 ? " (the token needs Contents: read, docs/infrastructure.md)" : "";
    throw new Error(`GitHub answered ${response.status} when asked for branch ${branch}${hint}`);
  }
  const date = (await response.json().catch(() => null))?.commit?.commit?.committer?.date;
  if (typeof date !== "string") throw new Error(`branch ${branch} shows no commit time`);
  return date;
}

// When a published file was last sent: the newest made_at under its name in the Almanac's list (docs/almanac.md › Files).
async function lastSent(name, almanac) {
  const response = await almanac.fetch("https://almanac/v1/files");
  const files = (await response.json().catch(() => null))?.files;
  if (!response.ok || !Array.isArray(files)) throw new Error(`the Almanac answered ${response.status} when asked for its files`);
  const times = files.filter((file) => file.name === name).map((file) => file.made_at).sort();
  if (!times.length) throw new Error(`the Almanac has no file ${name}`);
  return times.at(-1);
}

const named = (job) => (job.group ? `${job.workflow} ${job.group}` : job.workflow);

async function start(job, token, fetcher) {
  const response = await fetcher(DISPATCHES(job.workflow), {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`, Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "opengnss-clock",   // GitHub refuses requests without one
    },
    body: JSON.stringify({ ref: "main", ...(job.group ? { inputs: { group: job.group } } : {}) }),
  });
  if (!response.ok) throw new Error(`GitHub answered ${response.status}: ${(await response.text()).slice(0, 200)}`);
}

// One tick at `at` (the minute Cloudflare scheduled, even if it ran a little late): start what is due, log, ping.
export async function tick(at, env, fetcher = fetch) {
  const lines = [];
  let failed = false;
  const due = [];
  let watch = [];
  try {
    const response = await fetcher(TABLE_URL);
    if (!response.ok) throw new Error(`GitHub answered ${response.status}`);
    const table = await response.json();
    watch = table.watch;
    if (!Array.isArray(watch)) {   // absent included: a watchdog that quietly watches nothing is the failure to catch
      watch = [];
      failed = true;
      lines.push("FAILED to read the schedule table's watch list: it is not a list");
    }
    for (const job of table.jobs) {
      try {
        if (matches(job.cron, at)) due.push(job);
      } catch (error) {   // one bad line is reported on every tick; the other lines still run
        failed = true;
        lines.push(`FAILED to read the line for ${named(job)}: ${error.message}`);
      }
    }
  } catch (error) {
    failed = true;
    lines.push(`FAILED to read the schedule table ${TABLE_URL}: ${error.message}`);
  }
  const token = (env.GITHUB_TOKEN ?? "").trim();
  const started = new Set();
  for (const job of due) {
    try {
      if (!token) throw new Error("the GITHUB_TOKEN secret is not set");
      await start(job, token, fetcher);
      started.add(named(job));
      lines.push(`started ${named(job)}`);
    } catch (error) {
      failed = true;
      lines.push(`FAILED to start ${named(job)}: ${error.message}`);
    }
  }
  // The watchdog (docs/almanac.md): each engine's last write is its as_of in the Almanac's pointer, or, for a row with
  // a branch, that branch's newest commit. In the hour after its cadence plus grace, an engine still silent is
  // restarted once: once, because a run of its workflow (and group) created since that moment (GitHub's own record, no
  // state kept here) means it was already restarted, or ran on its own. After the hour only a line a day remains; each
  // engine's own Healthchecks check (almanac-write, coverage-map, uere-map, archive-news, rinex-check) emails meanwhile.
  let pointer = null;
  try {
    const response = await env.ALMANAC.fetch("https://almanac/v1/snapshot/latest");
    const body = await response.json().catch(() => null);
    if (response.status === 404 && body?.problem === NOTHING_PUBLISHED) {
      pointer = null;   // the Almanac has published nothing yet: nothing to watch
    } else if (!response.ok || !body?.as_of || typeof body.as_of !== "object" || Array.isArray(body.as_of)) {
      throw new Error(`Almanac answered ${response.status}${body?.problem ? `: ${body.problem}` : ""}`);
    } else {
      pointer = body;
    }
  } catch (error) {
    failed = true;
    lines.push(`FAILED to read the Almanac pointer: ${error.message}`);
  }
  for (const row of watch) {
    try {
      const cadence = row.cadence_hours, grace = row.grace_hours;   // numbers as written: null is never 0
      if (typeof row.workflow !== "string" || !(Number.isFinite(cadence) && cadence > 0) || !(Number.isFinite(grace) && grace >= 0)) {
        throw new Error("its watch row needs workflow, cadence_hours above 0 and grace_hours of 0 or more");
      }
      let last;
      if ("branch" in row) {
        if (typeof row.branch !== "string" || !row.branch) throw new Error("its branch must be a branch name");
        if (!token) throw new Error("the GITHUB_TOKEN secret is not set");
        last = await lastCommit(row.branch, token, fetcher);
      } else if ("file" in row) {
        last = await lastSent(row.file, env.ALMANAC);
      } else {
        if (!pointer) continue;   // nothing published yet, or the pointer's failure is already reported
        if (typeof row.engine !== "string" || !(row.engine in pointer.as_of)) {
          throw new Error("the Almanac reports no such engine in as_of (check the watch row's engine)");
        }
        last = pointer.as_of[row.engine];
      }
      const hours = cadence + grace, unchecked = "file" in row || row.own_check === false;
      if (last == null) continue;   // never written: nothing to measure silence from
      const deadline = Date.parse(last) + hours * 3_600_000;
      if (!Number.isFinite(deadline)) throw new Error(`its as_of is not a time: ${JSON.stringify(last)}`);
      const lateBy = at.getTime() - deadline;
      if (lateBy <= 0) continue;
      if (lateBy <= RESTART_WINDOW_MS) {
        if (!token) throw new Error("the GITHUB_TOKEN secret is not set");
        if (started.has(named(row))) continue;   // started on its schedule this tick; GitHub may not list that run yet
        if (await ranSince(row, new Date(deadline), token, fetcher)) continue;
        await start(row, token, fetcher);
        lines.push(`re-started ${named(row)}: ${row.engine} last wrote ${last}`);
      } else if (unchecked && lateBy <= RESTART_WINDOW_MS + 3 * TICK_MS) {   // three ticks: a lost one never hides it
        throw new Error(`silent since ${last}`);
      } else if (at.getUTCHours() === 0 && at.getUTCMinutes() === 0) {
        if (unchecked) throw new Error(`silent since ${last}`);
        lines.push(`${row.engine} silent since ${last}`);
      }
    } catch (error) {   // one bad row or engine never stops the others
      failed = true;
      lines.push(`FAILED to watch ${row?.engine ?? "a watch row"}: ${error.message}`);
    }
  }
  const stamp = at.toISOString().slice(0, 16) + "Z";
  for (const line of lines) (line.startsWith("FAILED") ? console.error : console.log)(`${stamp} ${line}`);
  const key = (env.HEALTHCHECKS_PING_KEY ?? "").trim();   // a pasted key can carry a newline
  if (lines.length && key) {
    try {
      const response = await fetcher(`https://hc-ping.com/${key}/${CHECK}/${failed ? 1 : 0}`,
        { method: "POST", body: lines.map((line) => `${stamp} ${line}`).join("\n") });
      if (!response.ok) throw new Error(`answered ${response.status}`);
    } catch (error) {
      console.error(`${stamp} Healthchecks.io did not take this report (${error.message}). A 404 means the ping key is wrong or there is no check with the slug ${CHECK}.`);
    }
  }
  return { lines, failed };
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(tick(new Date(event.scheduledTime), env));
  },
};
