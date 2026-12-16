// The clock (issue 42): starts the project's jobs on time. GitHub drops or delays scheduled runs (2 to 15 Dec 2026:
// 25 of 168 orbital runs, 25 of 112 news and 20 of 56 X runs never ran; daily jobs ran 9 to 20 hours late), so the
// jobs have no GitHub schedules any more. Cloudflare runs this Worker every 5 minutes (wrangler.toml). Each time it
// reads the one schedule table, evidence/schedule.json, from main, and starts every job whose line matches that minute
// with GitHub's workflow_dispatch API, on main; an archive.yml job also gets its group.
//
// Every start and every failure is logged (npx wrangler tail, or Workers Logs in the Cloudflare dashboard). When the
// HEALTHCHECKS_PING_KEY secret is set, each tick that started anything, or failed to, pings the Healthchecks.io check
// "clock": /0 when every start worked, /1 when anything failed, with the log lines as the body. Healthchecks.io then
// emails on a failure, or when no tick has reported for the check's period plus grace time.
// Subrequests per tick (50 allowed on the free plan): 1 for the table, 1 per job due (no two lines share a minute today), 1 ping.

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
  try {
    const response = await fetcher(TABLE_URL);
    if (!response.ok) throw new Error(`GitHub answered ${response.status}`);
    for (const job of (await response.json()).jobs) {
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
