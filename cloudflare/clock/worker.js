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
// After due jobs, the Almanac pointer is read over its service binding. An engine can be restarted only in the
// 5 minutes strictly after its deadline, then gets hourly silence lines. Healthchecks almanac-write alerts on silence.
// Subrequests per tick: 1 table, 1 per due job, 1 pointer, at most 1 restart per watched engine, 1 ping.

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
    watch = table.watch ?? [];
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
  for (const job of due) {
    try {
      if (!token) throw new Error("the GITHUB_TOKEN secret is not set");
      await start(job, token, fetcher);
      lines.push(`started ${named(job)}`);
    } catch (error) {
      failed = true;
      lines.push(`FAILED to start ${named(job)}: ${error.message}`);
    }
  }
  let pointer;
  try {
    const response = await env.ALMANAC.fetch("https://almanac/v1/snapshot/latest");
    if (response.status !== 404) {   // Nothing has been published yet: quiet, with no restart.
      if (!response.ok) throw new Error(`Almanac answered ${response.status}`);
      pointer = await response.json();
      if (!pointer?.as_of || typeof pointer.as_of !== "object" || Array.isArray(pointer.as_of)) {
        throw new Error("as_of is not an engine-to-time map");
      }
      for (const row of watch) {
        const last = pointer.as_of[row.engine];
        if (last !== null && (typeof last !== "string" || !Number.isFinite(Date.parse(last)))) {
          throw new Error(`${row.engine} as_of is not a time or null`);
        }
      }
    }
  } catch (error) {
    pointer = null;
    failed = true;
    lines.push(`FAILED to read the Almanac pointer: ${error.message}`);
  }
  if (pointer) {
    for (const row of watch) {
      const last = pointer.as_of[row.engine];
      // A null has no deadline from which to calculate a one-time restart. Keep its hourly silence report.
      const lateBy = last === null ? Infinity
        : at.getTime() - (Date.parse(last) + (row.cadence_hours + row.grace_hours) * 3_600_000);
      if (lateBy <= 0) continue;
      if (lateBy < 5 * 60_000) {
        try {
          if (!token) throw new Error("the GITHUB_TOKEN secret is not set");
          await start(row, token, fetcher);
          lines.push(`re-started ${row.workflow}: ${row.engine} last wrote ${last}`);
        } catch (error) {
          failed = true;
          lines.push(`FAILED to re-start ${row.workflow}: ${row.engine} last wrote ${last}: ${error.message}`);
        }
      } else if (at.getUTCMinutes() === 0) {
        lines.push(`${row.engine} silent since ${last}`);
      }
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
