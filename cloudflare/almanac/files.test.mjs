// The published files' routes (files.js), with Miniflare's real R2 and cache.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { test } from "node:test";
import { gzipSync } from "node:zlib";
import { localWorker } from "./local_worker.mjs";
import { handleFiles, handleKept, merged, NO_FILES } from "./files.js";

const BASE = "https://almanac.opengnss.org/v1/files";
const iso = (ms) => new Date(ms).toISOString().slice(0, 19) + "Z";
const today = (back = 0) => iso(Date.now() - back * 86_400_000).slice(0, 10);
const pack = (value) => gzipSync(JSON.stringify(value));
const sha = (bytes) => createHash("sha256").update(bytes).digest("hex");

async function harness(t, { limit = 1000 } = {}) {
  const mf = localWorker({
    r2Buckets: { SNAPSHOTS: "files-test" },
    ratelimits: { PUBLIC_FILES: { namespace_id: "2", simple: { limit, period: 60 } } },
    bindings: { TOKEN_REGISTRY: "registry", TOKEN_STATUS: "status", TOKEN_RISK: "risk", TOKEN_DECIDER: "decider", TOKEN_EXPORT: "export" },
  });
  t.after(() => mf.dispose());
  const call = (path, options = {}, token = "registry") =>
    mf.dispatchFetch(BASE + path, { ...options, headers: token ? { Authorization: `Bearer ${token}`, ...options.headers } : options.headers });
  const store = async (name, value, day = null) => {
    const body = pack(value);
    const answer = await call(`/${name}/${day ?? "current"}/${sha(body)}.json.gz`, { method: "PUT", body });
    assert.equal(answer.status, 200, await answer.clone().text());
    return { name, day, sha256: sha(body) };
  };
  const name = (files, made_at = iso(Date.now()), run = "123") =>
    call("", { method: "POST", body: JSON.stringify({ run, made_at, files }) });
  const catalogue = async () => (await (await call("", {}, null)).json()).files;
  return { mf, call, store, name, catalogue, bucket: await mf.getR2Bucket("SNAPSHOTS") };
}

test("a file is current only once named, is read back byte for byte, and its entry says what it is", async (t) => {
  const h = await harness(t);
  const none = await h.call("", {}, null);
  assert.equal(none.status, 404);
  assert.equal((await none.json()).problem, NO_FILES);
  const file = await h.store("orbit_gap", { day: "2026-12-26" });
  assert.equal((await h.call("", {}, null)).status, 404);
  const made = iso(Date.now() - 60_000);
  assert.equal((await h.name([file], made)).status, 200);
  const [entry] = await h.catalogue();
  const bytes = pack({ day: "2026-12-26" });
  assert.deepEqual(entry, { name: "orbit_gap", day: null, key: `files/orbit_gap/current/${file.sha256}.json.gz`, sha256: file.sha256,
    size: bytes.length, made_at: made, run: "123" });
  for (let i = 0; i < 2; i += 1) {   // from R2, then from the cache
    const read = await h.mf.dispatchFetch(`https://almanac.opengnss.org/v1/${entry.key}`);
    assert.equal(sha(Buffer.from(await read.arrayBuffer())), file.sha256);
    assert.match(read.headers.get("Cache-Control"), /immutable/);
  }
});

test("only the registry token writes, and only by PUT and POST", async (t) => {
  const h = await harness(t);
  const body = pack({ a: 1 });
  const path = `/orbit_gap/current/${sha(body)}.json.gz`;
  for (const [token, status] of [[null, 401], ["wrong", 401], ["status", 403], ["risk", 403], ["decider", 403], ["export", 403]]) {
    assert.equal((await h.call(path, { method: "PUT", body }, token)).status, status);
    assert.equal((await h.call("", { method: "POST", body: "{}" }, token)).status, status);
  }
  assert.equal((await h.call(path, { method: "DELETE" })).status, 405);
  assert.equal((await h.call("", { method: "PUT", body })).status, 405);
  assert.equal((await h.bucket.list()).objects.length, 0);
});

test("other bytes than the address names, no gzip, too many bytes and other addresses are refused, and nothing is stored", async (t) => {
  const h = await harness(t);
  const good = pack({ a: 1 });
  const put = async (path, body) => (await h.call(path, { method: "PUT", body })).status;
  assert.equal(await put(`/orbit_gap/current/${sha(good)}.json.gz`, pack({ a: 2 })), 422);
  const plain = Buffer.from("{}");
  assert.equal(await put(`/orbit_gap/current/${sha(plain)}.json.gz`, plain), 422);
  const big = Buffer.alloc(8_000_001);
  // refused before it is read whole: the sender may find the connection closed before it reads the answer
  const cut = (error) => { if (["EPIPE", "ECONNRESET"].includes(error.cause?.code)) return 413; throw error; };
  assert.equal(await put(`/orbit_gap/current/${sha(big)}.json.gz`, big).catch(cut), 413);
  for (const path of [`/orbit_gap/${sha(good)}.json.gz`, `/orbit_gap/2026-02-30/${sha(good)}.json.gz`, `/a/b/c/${sha(good)}.json.gz`,
    `/9x/current/${sha(good)}.json.gz`, "/catalogue.json"]) assert.equal(await put(path, good), 422, path);
  assert.equal((await h.bucket.list()).objects.length, 0);
});

test("a run's files become current together or not at all", async (t) => {
  const h = await harness(t);
  const stored = await h.store("uere-GPS", { a: 1 }, today());
  const absent = { name: "uere-QZSS", day: today(), sha256: "a".repeat(64) };
  const answer = await h.name([stored, absent]);
  assert.equal(answer.status, 422);
  assert.match((await answer.json()).problems[0], /uere-QZSS.*not stored/);
  assert.equal((await h.call("", {}, null)).status, 404);
  const bad = [
    [[{ ...stored, day: today(-3) }], /two days ahead/], [[{ ...stored, day: "2026-02-30" }], /must be a date/], [[stored, stored], /twice/],
    [[], /1 to 100/], [[null], /needs a name/], [[{ ...stored, day: undefined }], /./],
  ];
  for (const [files, problem] of bad) {
    const refused = await h.name(files);
    assert.equal(refused.status, 422, JSON.stringify(files));
    assert.match((await refused.json()).problems.join(), problem);
  }
  assert.equal((await h.name([stored], iso(Date.now() + 600_000))).status, 422);
  assert.equal((await h.name([stored], "today")).status, 422);
  for (const body of ["", "[]", "null", "{"]) assert.equal((await h.call("", { method: "POST", body })).status, 422);
});

test("an older file never replaces a newer one, and the same one again changes nothing", async (t) => {
  const h = await harness(t);
  const [older, newer] = [await h.store("latest_gnss", { n: 1 }), await h.store("latest_gnss", { n: 2 })];
  const [early, late] = [iso(Date.now() - 120_000), iso(Date.now() - 60_000)];
  await h.name([newer], late);
  const before = await h.catalogue();
  const answer = await h.name([older], early);
  assert.equal(answer.status, 200);
  assert.equal((await answer.json()).files[0].sha256, newer.sha256);
  await h.name([newer], late);
  assert.deepEqual(await h.catalogue(), before);
});

test("each name keeps its newest three days, whatever the others have", () => {
  const entry = (name, day, made_at = "2026-12-27T00:00:00Z") => ({ name, day, made_at });
  const held = [entry("uere-GPS", "2026-12-25"), entry("uere-GPS", "2026-12-26"), entry("uere-GPS", "2026-12-27"), entry("uere-QZSS", "2026-12-24"), entry("orbit_gap", null)];
  const next = merged(held, [entry("uere-GPS", "2026-12-28")]);
  assert.deepEqual(next.map(({ name, day }) => `${name} ${day}`),
    ["orbit_gap null", "uere-GPS 2026-12-26", "uere-GPS 2026-12-27", "uere-GPS 2026-12-28", "uere-QZSS 2026-12-24"]);
});

// The bucket h.bucket, with every file stored and the list last changed two hours ago.
function aged(h) {
  const before = Date.now() - 7_200_000;
  const real = Object.fromEntries(["head", "put", "delete"].map((name) => [name, (...args) => h.bucket[name](...args)]));
  return { ...real,
    get: async (key) => {
      const object = await h.bucket.get(key);
      return object && { etag: object.etag, json: async () => ({ ...await object.json(), updated_at: iso(before) }) };
    },
    list: async (options) => ({ objects: (await h.bucket.list(options)).objects.map(({ key }) => ({ key, uploaded: new Date(before) })) }) };
}

test("a replaced file stays one send longer; then it goes, as does one never named", async (t) => {
  const h = await harness(t);
  const versions = [];
  for (let n = 0; n < 3; n += 1) versions.push(await h.store("latest_news", { n }));
  const other = await h.store("latest_gnss", { n: 9 });
  const name = (file, back) => handleFiles(new Request(BASE, { method: "POST",
    body: JSON.stringify({ run: "1", made_at: iso(Date.now() - back), files: [file] }) }), { SNAPSHOTS: aged(h) }, null, "registry");
  const stored = async () => (await h.bucket.list({ prefix: "files/latest_" })).objects.map(({ key }) => key.split("/").pop().slice(0, 64));
  assert.equal((await name(versions[0], 3000)).status, 200);
  assert.deepEqual((await stored()).sort(), [versions[0].sha256, other.sha256].sort());   // the other two were never named
  await h.store("latest_news", { n: 1 });
  await name(versions[1], 2000);
  assert.ok((await stored()).includes(versions[0].sha256));
  await h.store("latest_news", { n: 2 });
  await name(versions[2], 1000);
  assert.deepEqual((await stored()).sort(), [versions[1].sha256, versions[2].sha256, other.sha256].sort());
});

// That bucket, with `during` run once, in the middle of its next `method`.
function meanwhile(h, method, during) {
  const real = aged(h);
  const plain = real[method];
  return { ...real, [method]: async (...args) => {
    const answer = await plain(...args);
    const once = during;
    during = null;
    await once?.();
    return answer;
  } };
}
const nameIn = (bucket, file, back = 0) => handleFiles(new Request(BASE, { method: "POST",
  body: JSON.stringify({ run: "1", made_at: iso(Date.now() - back), files: [file] }) }), { SNAPSHOTS: bucket }, null, "registry");
const keyOf = (file) => `files/${file.name}/${file.day ?? "current"}/${file.sha256}.json.gz`;

test("a replaced file that becomes current again while it is being cleared is not deleted", async (t) => {
  const h = await harness(t);
  const [first, second] = [await h.store("latest_news", { n: 1 }), await h.store("latest_news", { n: 2 })];
  await h.name([first], iso(Date.now() - 9000));
  await h.name([second], iso(Date.now() - 8000));
  const third = await h.store("latest_news", { n: 3 });
  // The third's send has listed the first as one to delete; another run then makes the first current.
  const bucket = meanwhile(h, "list", async () => assert.equal((await h.name([first], iso(Date.now()))).status, 200));
  assert.equal((await nameIn(bucket, third, 5000)).status, 200);
  assert.deepEqual((await h.catalogue()).map(({ sha256 }) => sha256), [first.sha256]);
  assert.ok(await h.bucket.head(keyOf(first)));
});

test("the same send again, its first answer lost, changes nothing and deletes nothing", async (t) => {
  const h = await harness(t);
  const [first, second] = [await h.store("latest_news", { n: 1 }), await h.store("latest_news", { n: 2 })];
  await h.name([first], iso(Date.now() - 9000));
  const send = JSON.stringify({ run: "1", made_at: iso(Date.now()), files: [second] });
  for (let i = 0; i < 2; i += 1) {
    const answer = await handleFiles(new Request(BASE, { method: "POST", body: send }), { SNAPSHOTS: meanwhile(h, "list") }, null, "registry");
    assert.equal((await answer.json()).files[0].sha256, second.sha256);
    assert.ok(await h.bucket.head(keyOf(first)));   // a reader may still hold the list that names it
  }
});

test("the same file sent again within two minutes of its first send deletes nothing: a reader may hold the list before it", async (t) => {
  const h = await harness(t);
  const [first, second] = [await h.store("latest_news", { n: 1 }), await h.store("latest_news", { n: 2 })];
  await h.name([first], iso(Date.now() - 9000));
  const old = { ...aged(h), get: (key) => h.bucket.get(key) };   // its files are old, its list is as recent as it is
  for (const back of [8000, 0]) assert.equal((await nameIn(old, second, back)).status, 200);
  assert.ok(await h.bucket.head(keyOf(first)));
  await nameIn(aged(h), second, -1000);   // two hours later it goes
  assert.equal(await h.bucket.head(keyOf(first)), null);
});

test("a run that arrives late leaves what it would have left in time: the newest of each name", () => {
  const entry = (name, run, made_at) => ({ name, day: null, run, made_at });
  const early = [entry("orbit_gap", "1", "2026-12-27T06:00:00Z"), entry("signals_heard", "1", "2026-12-27T06:00:00Z")];
  const late = [entry("orbit_gap", "2", "2026-12-27T14:00:00Z")];   // this run heard no signals
  assert.deepEqual(merged(merged([], late), early), merged(merged([], early), late));
});

test("two names that hold the same bytes are two files: clearing one leaves the other", async (t) => {
  const h = await harness(t);
  const [mine, theirs] = [await h.store("latest_news", { n: 1 }), await h.store("orbit_gap", { n: 1 })];
  assert.equal(mine.sha256, theirs.sha256);
  await h.name([mine, theirs], iso(Date.now() - 9000));
  for (const n of [2, 3]) await nameIn(meanwhile(h, "list"), await h.store("latest_news", { n }), 8000 - n * 1000);
  assert.equal(await h.bucket.head(keyOf(mine)), null);
  assert.ok(await h.bucket.head(keyOf(theirs)));
  assert.equal((await h.call(keyOf(theirs).slice("files".length), {}, null)).status, 200);
});

test("a send that loses the catalogue to another reads it again: both files are in it", async (t) => {
  const h = await harness(t);
  const [uere, coverage] = [await h.store("uere-GPS", { n: 1 }, today()), await h.store("coverage-GPS", { n: 1 }, today())];
  await h.name([await h.store("orbit_gap", { n: 1 })]);
  const bucket = meanwhile(h, "get", async () => assert.equal((await h.name([coverage])).status, 200));   // it has read the catalogue, not yet moved it
  assert.equal((await nameIn(bucket, uere)).status, 200);
  assert.deepEqual((await h.catalogue()).map(({ name }) => name), ["coverage-GPS", "orbit_gap", "uere-GPS"]);
});

test("a file stored in the last hour and not yet named is left alone", async (t) => {
  const h = await harness(t);
  const [mine, theirs] = [await h.store("latest_news", { n: 1 }), await h.store("latest_news", { n: 2 })];
  await h.name([mine]);
  assert.ok(await h.bucket.head(`files/latest_news/current/${theirs.sha256}.json.gz`));
});

test("writers at the same moment all get into the catalogue", async (t) => {
  const h = await harness(t);
  const files = await Promise.all(["uere-GPS", "coverage-GPS", "latest_news", "orbit_gap"].map((name) => h.store(name, { name })));
  const answers = await Promise.all(files.map((file) => h.name([file])));
  for (const answer of answers) assert.ok([200, 503].includes(answer.status));
  const named = files.filter((_, i) => answers[i].status === 200).map(({ name }) => name).sort();
  assert.deepEqual((await h.catalogue()).map(({ name }) => name).sort(), named);
  assert.ok(named.length >= 1);
});

test("storage that fails is answered 503, to be sent again, and a failed clearing does not undo the send", async (t) => {
  const h = await harness(t);
  const file = await h.store("orbit_gap", { n: 1 });
  const post = (bucket) => handleFiles(new Request(BASE, { method: "POST",
    body: JSON.stringify({ run: "1", made_at: iso(Date.now()), files: [file] }) }), { SNAPSHOTS: bucket }, null, "registry");
  const real = Object.fromEntries(["get", "head", "put", "delete", "list"].map((method) => [method, (...args) => h.bucket[method](...args)]));
  const down = async () => { throw new Error("R2 is down"); };
  for (const method of ["head", "get", "put"]) assert.equal((await post({ ...real, [method]: down })).status, 503, method);
  assert.equal((await post({ ...real, list: down })).status, 200);
  assert.equal((await h.catalogue()).length, 1);
});

test("reads are limited per address", async (t) => {
  const h = await harness(t, { limit: 2 });
  await h.name([await h.store("orbit_gap", { n: 1 })]);
  const seen = [];
  for (let i = 0; i < 3; i += 1) seen.push((await h.call("", { headers: { "CF-Connecting-IP": "192.0.2.1" } }, null)).status);
  assert.deepEqual(seen, [200, 200, 429]);
});

test("every file sent is kept for good beside the current ones, with a line for each send, and no address hands either out", async (t) => {
  const h = await harness(t);
  const days = [5, 4, 3, 2, 1, 0].map((back) => today(back));
  const files = [];
  for (const day of days) {
    files.push(await h.store("uere-GPS", { day }, day));
    const made = iso(Date.now() - 60_000 + files.length * 1000);
    for (let again = 0; again < 2; again += 1) assert.equal((await h.name([files.at(-1)], made, "77")).status, 200);   // a send repeated is one send
  }
  assert.deepEqual((await h.catalogue()).map(({ day }) => day), days.slice(3));   // the pages' list is as before: three days
  const names = async (prefix) => (await h.bucket.list({ prefix })).objects.map(({ key }) => key);
  assert.deepEqual(await names("kept/files/"), files.map(({ day, sha256 }) => `kept/files/uere-GPS/${day}/${sha256}.json.gz`));
  const kept = await h.bucket.get(`kept/files/uere-GPS/${days[0]}/${files[0].sha256}.json.gz`);
  assert.equal(sha(Buffer.from(await kept.arrayBuffer())), files[0].sha256);
  const sends = await names("kept/sends/");
  assert.equal(sends.length, days.length);
  const line = await (await h.bucket.get(sends[0])).json();
  assert.deepEqual({ run: line.run, files: line.files }, { run: "77", files: [files[0]] });
  for (const key of [kept.key, sends[0]]) {
    for (const path of [`files/${key}`, `files/../${key}`, `files/%2e%2e%2f${encodeURIComponent(key)}`, key, `snapshot/${key}`, `snapshot/${encodeURIComponent(key)}`]) {
      for (const token of [null, "registry", "export"]) {
        const answer = await h.mf.dispatchFetch(`https://almanac.opengnss.org/v1/${path}`, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
        assert.ok([404, 405].includes(answer.status), path);   // 405: files/../kept/ is /v1/kept/, which only takes files in
      }
    }
  }
});

test("the lines say which file was current when, also when the same bytes come back", async (t) => {
  const h = await harness(t);
  const [a, b] = [await h.store("latest_gnss", { n: 1 }), await h.store("latest_gnss", { n: 2 })];
  const sent = [a, b, a];
  for (let i = 0; i < 3; i += 1) await h.name([sent[i]], iso(Date.now() - 9000 + i * 1000));
  assert.equal((await h.bucket.list({ prefix: "kept/files/" })).objects.length, 2);
  const lines = (await h.bucket.list({ prefix: "kept/sends/" })).objects;
  const said = await Promise.all(lines.map(async ({ key }) => (await (await h.bucket.get(key)).json()).files[0].sha256));
  assert.deepEqual(said, sent.map(({ sha256 }) => sha256));   // their names sort by time
});

test("clearing never touches what is kept", async (t) => {
  const h = await harness(t);
  for (let n = 0; n < 4; n += 1) assert.equal((await nameIn(aged(h), await h.store("latest_news", { n }), 4000 - n * 1000)).status, 200);
  assert.equal((await h.bucket.list({ prefix: "files/latest_news/" })).objects.length, 2);
  assert.equal((await h.bucket.list({ prefix: "kept/files/latest_news/" })).objects.length, 4);
});

test("a file or a send that cannot be kept reaches the pages all the same, and the answer says it was not kept", async (t) => {
  const h = await harness(t);
  const real = Object.fromEntries(["get", "head", "put", "delete", "list"].map((method) => [method, (...args) => h.bucket[method](...args)]));
  let fails = async () => { throw new Error("R2 is down"); };
  const bucket = { ...real, put: async (key, ...rest) => (key.startsWith("kept/") ? fails() : h.bucket.put(key, ...rest)) };
  const body = pack({ n: 1 });
  const path = `orbit_gap/current/${sha(body)}.json.gz`;
  const put = async (where) => handleFiles(new Request(`${BASE}/${path}`, { method: "PUT", body }), { SNAPSHOTS: where }, path, "registry");
  const file = { name: "orbit_gap", day: null, sha256: sha(body) };
  for (const answer of [await put(bucket), await nameIn(bucket, file, 1000)]) {
    assert.equal(answer.status, 200);
    assert.equal((await answer.json()).kept, false);
  }
  assert.equal((await h.catalogue())[0].sha256, file.sha256);
  assert.equal((await handleKept(new Request(`${BASE}/${path}`, { method: "PUT", body }), { SNAPSHOTS: bucket }, path, "registry")).status, 503);
  fails = () => new Promise(() => {});   // never answers: the sender gives up after 30 s, so the Worker must before
  const from = Date.now();
  for (const answer of await Promise.all([put(bucket), nameIn(bucket, file, 1000)])) assert.equal((await answer.json()).kept, false);
  assert.ok(Date.now() - from < 10_000);
  assert.deepEqual((await h.bucket.list({ prefix: "kept/" })).objects, []);
  for (const answer of [await put(real), await nameIn(real, file, 1000)]) assert.equal((await answer.json()).kept, true);
  assert.equal((await h.bucket.list({ prefix: "kept/" })).objects.length, 2);
});

test("a file that is only kept is in no list, no address hands it out, and only the registry token stores it", async (t) => {
  const h = await harness(t);
  const body = pack({ ionosphere_map: "text" });
  const path = `uere-inputs/${today()}/${sha(body)}.json.gz`;
  const ask = (method, token, of = path, bytes = body) => h.mf.dispatchFetch(`https://almanac.opengnss.org/v1/kept/${of}`,
    { method, headers: token ? { Authorization: `Bearer ${token}` } : {}, ...(method === "GET" ? {} : { body: bytes }) });
  for (const [token, status] of [[null, 401], ["wrong", 401], ["status", 403], ["export", 403]]) assert.equal((await ask("PUT", token)).status, status);
  assert.equal((await ask("PUT", "registry", path, pack({ other: 1 }))).status, 422);
  assert.equal((await ask("PUT", "registry", "sends/x.json")).status, 422);
  assert.equal((await h.bucket.list()).objects.length, 0);
  for (let again = 0; again < 2; again += 1) assert.equal((await (await ask("PUT", "registry")).json()).key, `kept/files/${path}`);
  assert.deepEqual((await h.bucket.list()).objects.map(({ key }) => key), [`kept/files/${path}`]);
  for (const token of [null, "registry", "export"]) {
    assert.equal((await ask("GET", token)).status, 405);
    assert.equal((await h.call(`/${path}`, {}, token)).status, 404);
  }
  assert.equal((await ask("DELETE", "registry")).status, 405);
  assert.equal((await h.name([{ name: "uere-inputs", day: today(), sha256: sha(body) }])).status, 422);   // it cannot be made current
});
