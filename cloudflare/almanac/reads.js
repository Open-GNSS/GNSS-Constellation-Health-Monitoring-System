import { EXPORT_TABLES } from "./roles.js";
import { SNAPSHOT_KEY_RE } from "./snapshot.js";

export const json = (status, body, extraHeaders = {}) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json", ...extraHeaders } });

const addHeaders = (response, headers) => {
  const next = new Response(response.body, response);
  for (const [name, value] of Object.entries(headers)) next.headers.set(name, value);
  return next;
};

export async function rateLimit(request, limiter) {
  const ip = request.headers.get("CF-Connecting-IP") ?? "unknown";
  const { success } = await limiter.limit({ key: ip });
  if (!success) return json(429, { error: "rate_limited", problem: "too many requests" }, { "Retry-After": "60" });   // the window is a minute
  return null;
}

export async function handleSnapshotLatest(env) {
  const object = await env.SNAPSHOTS.get("latest.json");
  if (!object) return json(404, { error: "not_found", problem: "no snapshot has been published yet" });
  return json(200, await object.json(), { "Cache-Control": "public, max-age=60" });
}

export async function handleSnapshotByKey(env, key) {
  if (!SNAPSHOT_KEY_RE.test(key)) return json(404, { error: "not_found", problem: "unknown snapshot key" });
  const object = await env.SNAPSHOTS.get(key);
  if (!object) return json(404, { error: "not_found", problem: "unknown snapshot key" });
  // The bytes exactly as made: readers check them against the sha256 in the key and the pointer. The first
  // ones, to the end of 2026, are stored uncompressed.
  const body = object.httpMetadata?.contentEncoding === "gzip" ? object.body.pipeThrough(new DecompressionStream("gzip")) : object.body;
  return new Response(body, { status: 200, headers: { "content-type": "application/json", "Cache-Control": "public, max-age=31536000, immutable" } });
}

async function entityAndKindExist(env, entity, kind) {
  const checks = await env.DB.batch([
    env.DB.prepare("SELECT 1 AS ok FROM entity WHERE id = ?").bind(entity),
    env.DB.prepare("SELECT 1 AS ok FROM kind WHERE id = ?").bind(kind),
  ]);
  if (checks[0].results.length === 0) return `unknown entity '${entity}'`;
  if (checks[1].results.length === 0) return `unknown kind '${kind}'`;
  return null;
}

export async function handleTrace(request, env, entity, kind) {
  const limitResponse = await rateLimit(request, env.PUBLIC_READS);
  if (limitResponse) return limitResponse;

  const cache = caches.default;
  const cached = await cache.match(request);
  if (cached) return cached;

  const missing = await entityAndKindExist(env, entity, kind);
  if (missing) return json(404, { error: "not_found", problem: missing });

  const currentDecision = await env.DB.prepare(
    "SELECT d.id, d.entity_id AS entity, d.kind, d.value, d.valid_from, d.decided_at, d.rule, d.rule_version, d.run_id " +
    "FROM decision d LEFT JOIN decision newer ON newer.supersedes = d.id " +
    "WHERE newer.id IS NULL AND d.entity_id = ? AND d.kind = ? LIMIT 1"
  ).bind(entity, kind).first();
  if (!currentDecision) return json(200, { entity, kind, decision: null, inputs: [] }, { "Cache-Control": "public, max-age=300" });

  const inputRows = await env.DB.prepare(
    "SELECT di.role, di.why, a.id AS assertion_id, a.value, a.observed_at, a.evidence, " +
    "s.id AS source_id, s.name AS source_name, s.origin AS source_origin, " +
    "CASE WHEN r.id IS NULL THEN 0 ELSE 1 END AS retracted " +
    "FROM decision_input di " +
    "JOIN assertion a ON a.id = di.assertion_id " +
    "LEFT JOIN source s ON s.id = a.source_id " +
    "LEFT JOIN retraction r ON r.assertion_id = a.id " +
    "WHERE di.decision_id = ? ORDER BY a.id"
  ).bind(currentDecision.id).all();

  const response = json(200, {
    entity,
    kind,
    decision: currentDecision,
    inputs: inputRows.results.map((row) => ({
      assertion: row.assertion_id,
      role: row.role,
      why: row.why,
      value: row.value,
      observed_at: row.observed_at,
      evidence: row.evidence,
      source: row.source_id ? { id: row.source_id, name: row.source_name, origin: row.source_origin } : null,
      retracted: Boolean(row.retracted),
    })),
  }, { "Cache-Control": "public, max-age=300" });

  await cache.put(request, response.clone());
  return response;
}

export async function handleHistory(request, env, entity, kind) {
  const limitResponse = await rateLimit(request, env.PUBLIC_READS);
  if (limitResponse) return limitResponse;

  const cache = caches.default;
  const cached = await cache.match(request);
  if (cached) return cached;

  const missing = await entityAndKindExist(env, entity, kind);
  if (missing) return json(404, { error: "not_found", problem: missing });

  const history = await env.DB.prepare(
    "SELECT d.id, d.value, d.valid_from, d.decided_at, d.rule, d.rule_version, d.run_id, di.why, s.name AS source " +
    "FROM decision d " +
    "LEFT JOIN decision_input di ON di.decision_id = d.id AND di.role = 'won' " +
    "LEFT JOIN assertion a ON a.id = di.assertion_id " +
    "LEFT JOIN source s ON s.id = a.source_id " +
    "WHERE d.entity_id = ? AND d.kind = ? " +
    "ORDER BY d.decided_at, d.id"
  ).bind(entity, kind).all();

  const response = json(200, {
    entity,
    kind,
    decisions: history.results.map((row) => ({
      id: row.id,
      value: row.value,
      valid_from: row.valid_from,
      decided_at: row.decided_at,
      rule: row.rule,
      rule_version: row.rule_version,
      run_id: row.run_id,
      why: row.why ?? null,
      source: row.source ?? null,
    })),
  }, { "Cache-Control": "public, max-age=300" });

  await cache.put(request, response.clone());
  return response;
}

export async function handleExport(request, env, table) {
  if (!EXPORT_TABLES.includes(table)) return json(404, { error: "not_found", problem: `unknown table '${table}'` });

  const url = new URL(request.url);
  const afterRaw = url.searchParams.get("after") ?? "0";
  if (!/^[0-9]{1,15}$/.test(afterRaw)) return json(400, { error: "bad_request", problem: "query parameter 'after' must be a non-negative integer" });
  const after = Number(afterRaw);

  // One cutoff for the whole export: only rows written by runs up to `until`, so a write that lands while the
  // export pages through the tables is left out of every table alike, and the dump restores with its keys whole.
  const untilRaw = url.searchParams.get("until") ?? "";
  if (!/^[1-9][0-9]{0,14}$/.test(untilRaw)) return json(400, { error: "bad_request", problem: "query parameter 'until' (the newest run to include) is required" });
  const until = Number(untilRaw);
  const cutoff = table === "run" ? "id <= ?"
    : table === "decision_input" ? "decision_id IN (SELECT id FROM decision WHERE run_id <= ?)"
    : "run_id <= ?";
  const query = `SELECT rowid AS rowid_, * FROM "${table}" WHERE rowid > ? AND ${cutoff} ORDER BY rowid LIMIT 5000`;
  // A cutoff past the newest committed run would let a later write into some tables and not others: refused.
  const [newest, rows] = await env.DB.batch([env.DB.prepare("SELECT COALESCE(MAX(id), 0) AS id FROM run"),
    env.DB.prepare(query).bind(after, until)]);
  if (until > Number(newest.results[0].id)) {
    return json(400, { error: "bad_request", problem: "query parameter 'until' names a run not yet written" });
  }
  const next = rows.results.length === 5000 ? rows.results.at(-1).rowid_ : null;
  return json(200, { table, rows: rows.results, next });
}

export async function handleHealth(env) {
  try {
    await env.DB.prepare("SELECT 1 AS ok").first();
    return json(200, { ok: true });
  } catch (error) {
    return json(503, { ok: false, error: String(error?.message ?? error) });
  }
}

export function methodNotAllowed(allowed) {
  return json(405, { error: "method_not_allowed", problem: "method not allowed for this route" }, { Allow: allowed });
}
