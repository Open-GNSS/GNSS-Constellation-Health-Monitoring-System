const textEncoder = new TextEncoder();

export const SNAPSHOT_KEY_RE = /^snapshots\/[0-9]{10}-[0-9a-f]{64}\.json$/;

const jsonRows = (batchResult, index) => batchResult[index]?.results ?? [];

export const isoNow = () => new Date().toISOString().slice(0, 19) + "Z";

export async function sha256Hex(input) {
  const bytes = typeof input === "string" ? textEncoder.encode(input) : input;
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return [...new Uint8Array(digest)].map((part) => part.toString(16).padStart(2, "0")).join("");
}

export async function readLatestPointer(bucket) {
  const object = await bucket.get("latest.json");
  if (!object) return null;
  const body = await object.text();
  return { pointer: JSON.parse(body), etag: object.httpEtag };
}

// The snapshot's time is the newest run's own recorded time, read in the same transaction as its rows: no clock, so a
// snapshot is a function of the database alone. The same version always gives the same bytes, and every period in
// effect at the last write is in it (one cutoff for PRN and slot alike).
const CUTOFF = "(SELECT MAX(recorded_at) FROM run)";

export async function buildSnapshot(env) {
  const batch = await env.DB.batch([
    env.DB.prepare(`SELECT COALESCE(MAX(id), 0) AS version, ${CUTOFF} AS now FROM run`),
    env.DB.prepare("SELECT engine, MAX(finished_at) AS finished_at FROM run WHERE result = 'ok' AND engine <> 'migration' GROUP BY engine"),
    env.DB.prepare("SELECT id, name FROM constellation ORDER BY id"),
    env.DB.prepare("SELECT id, constellation, name, orbit_class FROM plane ORDER BY id"),
    env.DB.prepare("SELECT id, plane, name, longitude_deg FROM slot ORDER BY id"),
    env.DB.prepare("SELECT svn, constellation, block, launch, name FROM satellite ORDER BY svn"),
    env.DB.prepare(
      "SELECT i.svn, i.scheme, i.value FROM satellite_identifier i " +
      "JOIN (" +
      "  SELECT svn, scheme, MAX(COALESCE(valid_from, '')) AS max_from FROM satellite_identifier " +
      `  WHERE valid_from IS NULL OR valid_from <= ${CUTOFF} GROUP BY svn, scheme` +
      ") current ON current.svn = i.svn AND current.scheme = i.scheme AND COALESCE(i.valid_from, '') = current.max_from"
    ),
    env.DB.prepare(
      "SELECT sp.svn, sp.slot FROM slot_period sp " +
      "JOIN (" +
      `  SELECT svn, MAX(valid_from) AS max_from FROM slot_period WHERE valid_from <= ${CUTOFF} GROUP BY svn` +
      ") current ON current.svn = sp.svn AND current.max_from = sp.valid_from"
    ),
    env.DB.prepare(
      "SELECT d.id, d.entity_id AS entity, d.kind, d.value, d.valid_from, d.decided_at, d.rule, d.rule_version, " +
      "di.why, s.name AS source, a.evidence " +
      "FROM decision d " +
      "LEFT JOIN decision newer ON newer.supersedes = d.id " +
      "LEFT JOIN decision_input di ON di.decision_id = d.id AND di.role = 'won' " +
      "LEFT JOIN assertion a ON a.id = di.assertion_id " +
      "LEFT JOIN source s ON s.id = a.source_id " +
      "WHERE newer.id IS NULL " +
      "ORDER BY d.id"
    ),
    env.DB.prepare(
      "SELECT di.decision_id, di.assertion_id, di.role, di.why, a.value, s.id AS source_id, s.name AS source_name, s.origin " +
      "FROM decision_input di JOIN decision d ON d.id = di.decision_id " +
      "LEFT JOIN decision newer ON newer.supersedes = d.id " +
      "JOIN assertion a ON a.id = di.assertion_id JOIN source s ON s.id = a.source_id " +
      "WHERE newer.id IS NULL ORDER BY di.decision_id, di.assertion_id"
    ),
  ]);

  const version = Number(jsonRows(batch, 0)[0]?.version ?? 0);
  const now = jsonRows(batch, 0)[0]?.now ?? isoNow();
  const asOf = { status: null, registry: null, decider: null, risk: null };
  for (const row of jsonRows(batch, 1)) {
    if (row.engine in asOf) asOf[row.engine] = row.finished_at;
  }

  const idsBySvn = new Map();
  for (const row of jsonRows(batch, 6)) {
    if (!idsBySvn.has(row.svn)) idsBySvn.set(row.svn, { prn: null, norad: null, cospar: null });
    if (row.scheme === "PRN") idsBySvn.get(row.svn).prn = row.value;
    if (row.scheme === "NORAD") idsBySvn.get(row.svn).norad = row.value;
    if (row.scheme === "COSPAR") idsBySvn.get(row.svn).cospar = row.value;
  }

  const slotBySvn = new Map(jsonRows(batch, 7).map((row) => [row.svn, row.slot]));
  const satellites = jsonRows(batch, 5).map((row) => ({
    svn: row.svn,
    constellation: row.constellation,
    block: row.block,
    launch: row.launch,
    name: row.name,
    prn: idsBySvn.get(row.svn)?.prn ?? null,
    norad: idsBySvn.get(row.svn)?.norad ?? null,
    cospar: idsBySvn.get(row.svn)?.cospar ?? null,
    slot: slotBySvn.get(row.svn) ?? null,
  }));

  const inputsByDecision = new Map();
  for (const row of jsonRows(batch, 9)) {
    if (!inputsByDecision.has(row.decision_id)) inputsByDecision.set(row.decision_id, []);
    inputsByDecision.get(row.decision_id).push({ assertion: row.assertion_id, role: row.role, why: row.why,
      value: row.value, source: { id: row.source_id, name: row.source_name, origin: row.origin } });
  }
  const decisions = jsonRows(batch, 8).map((row) => ({
    id: row.id,
    entity: row.entity,
    kind: row.kind,
    value: row.value,
    valid_from: row.valid_from,
    decided_at: row.decided_at,
    rule: row.rule,
    rule_version: row.rule_version,
    why: row.why ?? null,
    source: row.source ?? null,
    evidence: row.evidence ?? null,
    inputs: inputsByDecision.get(row.id) ?? [],
  }));

  return {
    version,
    now,
    as_of: asOf,
    constellations: jsonRows(batch, 2),
    planes: jsonRows(batch, 3),
    slots: jsonRows(batch, 4),
    satellites,
    decisions,
  };
}

const jsonPutOptions = { httpMetadata: { contentType: "application/json" } };

async function advanceLatestPointer(bucket, pointer, pointerBytes) {
  for (let attempt = 0; attempt < 3; attempt += 1) {
    const latest = await readLatestPointer(bucket);
    if (latest?.pointer?.version >= pointer.version) return latest.pointer;

    if (!latest) {
      // Create only if absent. An R2Conditional field, not an HTTP header name: a plain {"If-None-Match": "*"} is
      // silently ignored and would let a slower first write overwrite a newer pointer.
      const onlyIf = { etagDoesNotMatch: "*" };
      const created = await bucket.put("latest.json", pointerBytes, { ...jsonPutOptions, onlyIf });
      if (created) return pointer;
      continue;
    }

    const etag = String(latest.etag ?? "").replace(/^"(.*)"$/, "$1");
    const updated = await bucket.put("latest.json", pointerBytes, {
      ...jsonPutOptions,
      onlyIf: { etagMatches: etag },
    });
    if (updated) return pointer;
  }

  throw new Error("could not move latest.json forward");
}

export async function publishSnapshot(env) {
  const body = await buildSnapshot(env);
  const publishedAt = body.now;
  const snapshot = {
    schema: "almanac-snapshot/1",
    version: body.version,
    published_at: publishedAt,
    as_of: body.as_of,
    constellations: body.constellations,
    planes: body.planes,
    slots: body.slots,
    satellites: body.satellites,
    decisions: body.decisions,
  };

  const snapshotBytes = textEncoder.encode(JSON.stringify(snapshot));
  const sha256 = await sha256Hex(snapshotBytes);
  const key = `snapshots/${String(body.version).padStart(10, "0")}-${sha256}.json`;
  // Stored compressed, about a sixteenth of the size, and handed out as made (reads.js): the key and the pointer name the
  // bytes a reader gets. One already there has the same bytes and is left as it is.
  const packed = await new Response(new Blob([snapshotBytes]).stream().pipeThrough(new CompressionStream("gzip"))).arrayBuffer();
  await env.SNAPSHOTS.put(key, packed, { httpMetadata: { contentType: "application/json", contentEncoding: "gzip" }, onlyIf: { etagDoesNotMatch: "*" } });

  const pointer = {
    schema: "almanac-snapshot/1",
    version: body.version,
    sha256,
    key,
    published_at: publishedAt,
    as_of: body.as_of,
  };
  const pointerBytes = textEncoder.encode(JSON.stringify(pointer));
  const latest = await advanceLatestPointer(env.SNAPSHOTS, pointer, pointerBytes);
  return latest;
}

export async function ensureSnapshotAtLeastVersion(env, minVersion) {
  const latest = await readLatestPointer(env.SNAPSHOTS);
  if (latest?.pointer?.version >= minVersion) return latest.pointer;
  const pointer = await publishSnapshot(env);
  if (pointer.version < minVersion) throw new Error("snapshot pointer did not reach the required version");
  return pointer;
}
