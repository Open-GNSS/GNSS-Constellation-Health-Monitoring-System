// The files the dashboard reads (docs/almanac.md › Files): each one gzipped JSON, stored once under its own SHA-256, and
// one catalogue that says which are current. The files are stored first; then the catalogue moves once for all of a
// run's files, so a reader never sees half a run, and a crash in between leaves the old ones current.
// Every file sent is also kept for good under kept/, which no route reads and nothing here deletes: it is private.

import { methodNotAllowed, rateLimit } from "./reads.js";
import { ROLE_CONFIG } from "./roles.js";
import { isoNow, sha256Hex } from "./snapshot.js";
import { classify, parseIso, storage } from "./write.js";

const CATALOGUE = "files/catalogue.json";
const KEPT = "kept/";   // kept/files/... as sent, and one kept/sends/ line for each send
const KEEP_MS = 5000;
const SCHEMA = "almanac-files/1";
export const NO_FILES = "no file has been published yet";
// <name>/<day, or "current" for a file with one current copy>/<sha256>.json.gz
const PATH_RE = /^([a-z][A-Za-z0-9_-]{0,63})\/(\d{4}-\d{2}-\d{2}|current)\/([0-9a-f]{64})\.json\.gz$/;
const RUN_RE = /^[\x20-\x7E]{1,100}$/;
const MAX_FILE_BYTES = 8_000_000;   // the largest was 2.4 MB on 27 Dec 2026
const MAX_LIST_BYTES = 100_000;
const MAX_FILES = 100;
const DAYS_KEPT = 3;   // of each name: the newest day and the two before it, as the GitHub branches keep
const UNNAMED_KEPT_MS = 3_600_000;   // a file stored and not yet named may belong to a run that is about to name it
const LIST_HELD_MS = 120_000;   // a reader may use a list for 60 seconds after it changed, then fetch a file it names
const DAY_MS = 86_400_000;

const json = (status, body, headers = {}) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json", ...headers } });
const refused = (...problems) => json(422, { error: "refused", problems });
const pathOf = (name, day, sha256) => `${name}/${day ?? "current"}/${sha256}.json.gz`;
const dayMs = (day) => parseIso(`${day}T00:00:00Z`);

const writeRefusal = (role) => {
  if (!role) return json(401, { error: "unauthorized", problem: "missing or invalid bearer token" });
  return ROLE_CONFIG[role].writes.has("files") ? null : json(403, { error: "forbidden", problem: "token may not write files" });
};

export async function handleFiles(request, env, path, role) {
  if (request.method === "GET") return path === null ? await readCatalogue(request, env) : await readFile(request, env, path);
  if (request.method !== (path === null ? "POST" : "PUT")) return methodNotAllowed(path === null ? "GET, POST" : "GET, PUT");
  const refusal = writeRefusal(role);
  if (refusal) return refusal;
  try {
    return path === null ? await makeCurrent(request, env) : await storeFile(request, env, path);
  } catch (error) {
    return classify(error);
  }
}

async function catalogueNow(bucket) {
  const object = await storage(bucket.get(CATALOGUE));
  if (!object) return { files: [], etag: null, changed: 0 };
  const { files, updated_at } = await storage(object.json());
  return { files, etag: object.etag, changed: Date.parse(updated_at) };
}

async function readCatalogue(request, env) {
  const limited = await rateLimit(request, env.PUBLIC_FILES);
  if (limited) return limited;
  const object = await env.SNAPSHOTS.get(CATALOGUE);
  if (!object) return json(404, { error: "not_found", problem: NO_FILES });
  return new Response(object.body, { headers: { "content-type": "application/json", "Cache-Control": "public, max-age=60" } });
}

async function readFile(request, env, path) {
  if (!PATH_RE.test(path)) return json(404, { error: "not_found", problem: "unknown file" });
  const limited = await rateLimit(request, env.PUBLIC_FILES);
  if (limited) return limited;
  const cached = await caches.default.match(request);
  if (cached) return cached;
  const object = await env.SNAPSHOTS.get(`files/${path}`);
  if (!object) return json(404, { error: "not_found", problem: "unknown file" });
  // The stored bytes exactly as written: readers check them against the sha256 in the key and the catalogue.
  const response = new Response(object.body, { headers: { "content-type": "application/gzip", "Content-Length": String(object.size),
    "Cache-Control": "public, max-age=31536000, immutable" } });
  await caches.default.put(request, response.clone());
  return response;
}

async function bodyWithin(request, limit) {
  if (Number(request.headers.get("Content-Length") ?? 0) > limit) return null;
  const raw = await request.arrayBuffer();
  return raw.byteLength > limit ? null : raw;
}

// PUT /v1/kept/<name>/<day or current>/<sha256>.json.gz: a file kept and never published, such as what a map was made from.
export async function handleKept(request, env, path, role) {
  if (request.method !== "PUT") return methodNotAllowed("PUT");
  const refusal = writeRefusal(role);
  if (refusal) return refusal;
  try {
    return await storeFile(request, env, path, false);
  } catch (error) {
    return classify(error);
  }
}

// Stores a private copy, or fails after KEEP_MS: the sender waits 30 s for an answer, and the pages wait for the sender.
async function keep(bucket, key, bytes, options) {
  let timer;
  const late = new Promise((_, reject) => { timer = setTimeout(() => reject(new Error(`not stored in ${KEEP_MS} ms`)), KEEP_MS); });
  try {
    await Promise.race([bucket.put(KEPT + key, bytes, options), late]);
  } finally {
    clearTimeout(timer);
  }
}

// Whether the private copy was stored. One that fails never holds back what the pages need: the answer says it, and the
// sender (almanac/files.py) tries again once the files are current, then fails its job.
async function alsoKept(bucket, key, bytes, options) {
  try {
    await keep(bucket, key, bytes, options);
    return true;
  } catch (error) {
    console.log(`not kept: ${key}: ${error?.message ?? error}`);
    return false;
  }
}

// Stores the bytes; no reader sees them until makeCurrent names them. The same bytes again are the same file.
async function storeFile(request, env, path, publish = true) {
  const [, , day, sha256] = PATH_RE.exec(path) ?? [];
  if (!sha256 || (day !== "current" && dayMs(day) === null)) return refused("the address must be <name>/<day or current>/<sha256>.json.gz");
  const raw = await bodyWithin(request, MAX_FILE_BYTES);
  if (!raw) return json(413, { error: "too_large", problem: `a file may be at most ${MAX_FILE_BYTES} bytes` });
  const bytes = new Uint8Array(raw);
  if (bytes[0] !== 0x1f || bytes[1] !== 0x8b) return refused("the file is not gzip");
  if (await sha256Hex(bytes) !== sha256) return refused("the bytes received are not the ones the address names");
  const options = { httpMetadata: { contentType: "application/gzip" } };
  if (!publish) {
    await storage(keep(env.SNAPSHOTS, `files/${path}`, bytes, options));
    return json(200, { key: `${KEPT}files/${path}`, size: bytes.byteLength });
  }
  await storage(env.SNAPSHOTS.put(`files/${path}`, bytes, options));
  return json(200, { key: `files/${path}`, size: bytes.byteLength, kept: await alsoKept(env.SNAPSHOTS, `files/${path}`, bytes, options) });
}

function problemsIn(body, now) {
  const problems = [];
  if (!body || typeof body !== "object" || Array.isArray(body)) return ["the body must be an object"];
  if (typeof body.run !== "string" || !RUN_RE.test(body.run)) problems.push("run: must be printable text");
  const made = parseIso(body.made_at);
  if (made === null || made > now + 5 * 60_000) problems.push("made_at: must be UTC YYYY-MM-DDTHH:MM:SSZ, not in the future");
  if (!Array.isArray(body.files) || !body.files.length || body.files.length > MAX_FILES) return [...problems, `files: must list 1 to ${MAX_FILES} files`];
  const seen = new Set();
  body.files.forEach((file, i) => {
    const match = PATH_RE.exec(pathOf(file?.name, file?.day, file?.sha256));
    if (!match) return problems.push(`files[${i}]: needs a name, a day (or null) and a sha256`);
    if (file.day !== null) {   // a day far ahead would push the real ones out of the days kept
      const day = dayMs(file.day);
      if (day === null || day > now + 2 * DAY_MS) problems.push(`files[${i}].day: must be a date, at most two days ahead`);
    }
    const slot = `${file.name}/${file.day}`;
    if (seen.has(slot)) problems.push(`files[${i}]: ${slot} is listed twice`);
    seen.add(slot);
  });
  return problems;
}

// {"run", "made_at", "files": [{"name", "day" or null, "sha256"}]}: these stored files become current, all or none. A
// name and day that already has a newer one keeps it. Answers the entries now current for what was sent.
async function makeCurrent(request, env) {
  const raw = await bodyWithin(request, MAX_LIST_BYTES);
  let body = null;
  try { body = JSON.parse(new TextDecoder().decode(raw ?? new ArrayBuffer(0))); } catch { /* said below */ }
  const now = isoNow();
  const problems = problemsIn(body, Date.parse(now));
  if (problems.length) return refused(...problems);

  const sent = await Promise.all(body.files.map(async ({ name, day, sha256 }) => {
    const key = `files/${pathOf(name, day, sha256)}`;
    const object = await storage(env.SNAPSHOTS.head(key));
    return { name, day, key, sha256, size: object?.size ?? null, made_at: body.made_at, run: body.run };
  }));
  const missing = sent.filter((entry) => entry.size === null);
  if (missing.length) return refused(...missing.map((entry) => `${entry.key} is not stored: send the file first`));

  // Which files were current when: a kept file's own time says only when its bytes last came, not that they were never
  // named, came too late, or came back after others. Named by what was sent, so the same send again is the same line.
  const line = JSON.stringify({ run: body.run, made_at: body.made_at, files: sent.map(({ name, day, sha256 }) => ({ name, day, sha256 })) });
  const lineSha = await sha256Hex(new TextEncoder().encode(line));
  const kept = await alsoKept(env.SNAPSHOTS, `sends/${body.made_at}-${lineSha.slice(0, 12)}.json`, line, { httpMetadata: { contentType: "application/json" } });

  for (let attempt = 0; attempt < 5; attempt += 1) {
    const { files, etag, changed } = await catalogueNow(env.SNAPSHOTS);
    const next = merged(files, sent);
    const current = () => json(200, { files: next.filter((entry) => sent.some((mine) => mine.name === entry.name && mine.day === entry.day)), kept });
    // The same send again (its answer was lost), or an older one: no write, and no clearing, which would take the files
    // just replaced while readers still hold the list that names them.
    if (JSON.stringify(next) === JSON.stringify(files)) return current();
    const bytes = JSON.stringify({ schema: SCHEMA, updated_at: now, files: next });
    // Only over the catalogue just read: a writer that moved it meanwhile sends this one round again.
    const moved = await storage(env.SNAPSHOTS.put(CATALOGUE, bytes, { httpMetadata: { contentType: "application/json" },
      onlyIf: etag ? { etagMatches: etag } : { etagDoesNotMatch: "*" } }));
    if (!moved) continue;
    // Soon after another send, a reader may still hold the list before that one: what it names goes at a later send.
    if (Date.parse(now) - changed < LIST_HELD_MS) return current();
    try {
      // The files current until now stay one send longer: a reader may hold the catalogue that names them.
      const held = new Set([...files, ...next].map((entry) => entry.key));
      await clear(env.SNAPSHOTS, new Set(sent.map((entry) => entry.name)), held, Date.parse(now));
    } catch (error) {   // the files are current; what was not cleared goes at the next send of that name
      console.log(`files not cleared: ${error?.message ?? error}`);
    }
    return current();
  }
  return json(503, { error: "unavailable", problem: "other writers kept moving the catalogue; send the same request again" }, { "Retry-After": "5" });
}

export function merged(files, sent) {
  const slot = (entry) => `${entry.name}/${entry.day}`;
  const now = new Map(files.map((entry) => [slot(entry), entry]));
  for (const entry of sent) {
    if (!(now.get(slot(entry))?.made_at > entry.made_at)) now.set(slot(entry), entry);
  }
  const newest = new Map();
  for (const { name, day } of now.values()) {
    if (day && !(newest.get(name) > day)) newest.set(name, day);
  }
  return [...now.values()]
    .filter(({ name, day }) => !day || dayMs(day) > dayMs(newest.get(name)) - DAYS_KEPT * DAY_MS)
    .sort((a, b) => (slot(a) < slot(b) ? -1 : 1));
}

// Deletes these names' other stored files, those stored more than UNNAMED_KEPT_MS ago. The catalogue is read once more
// just before: a file listed here as old may have become current again since.
async function clear(bucket, names, held, now) {
  const old = [];
  for (const name of names) {
    const { objects } = await bucket.list({ prefix: `files/${name}/` });
    old.push(...objects.filter((object) => !held.has(object.key) && object.uploaded.getTime() < now - UNNAMED_KEPT_MS).map((object) => object.key));
  }
  if (!old.length) return;
  const named = new Set((await catalogueNow(bucket)).files.map((entry) => entry.key));
  const gone = old.filter((key) => !named.has(key));
  if (gone.length) await bucket.delete(gone.slice(0, 1000));   // R2 takes 1,000 keys at a time; the rest go at the next send
}
