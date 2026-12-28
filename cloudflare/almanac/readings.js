// The news engine's record (migrations/0006_news_reading.sql): checking what the news job sends, and the public read.
// The public read gives the fields named here and no others, so a column added later stays private until it is named.

import { json, rateLimit } from "./reads.js";
import { checkFields, checkTime } from "./write.js";

export const PUBLIC_FIELDS = ["id", "item_address", "text_sha256", "constellation", "constellation_words", "kind", "kind_words",
  "news_group", "item_use", "rocket", "satellites", "read_at"];
export const MAX_READINGS = 200;   // in one request
const PAGE = 500;

const CONSTELLATIONS = ["GPS", "Galileo", "GLONASS", "BeiDou", "BeiDou-2", "BeiDou-3", "NavIC", "QZSS", "none"];
const KINDS = ["launch happened", "launch planned", "satellite status", "other"];
const GROUPS = ["affects service now", "changes the constellation", "plans and policy", "background", "not about satellite navigation"];
const USES = ["page", "context", "ignored"];
const OUTCOMES = ["passed", "turned down", "held", "failed"];

// Each field: text with its longest length or its allowed values, or a number. Every one must be sent; "null" may be null.
const FORM = {
  item_address: { text: 2000 }, text_sha256: { text: 64 },
  constellation: { text: CONSTELLATIONS, null: true }, constellation_words: { text: 200, null: true },
  kind: { text: KINDS, null: true }, kind_words: { text: 200, null: true },
  news_group: { text: GROUPS, null: true }, item_use: { text: USES, null: true },
  rocket: { text: 200, null: true }, satellites: { text: 200, null: true },
  outcome: { text: OUTCOMES }, reason: { text: 200, null: true },
  model: { text: 100 }, prompt_version: { text: 100 },
  tokens_in: { whole: true, null: true }, tokens_cached: { whole: true, null: true }, tokens_out: { whole: true, null: true },
  cost_usd: { most: 1000, null: true }, duration_ms: { whole: true },
  rules_answer: { text: 500, null: true }, read_at: { text: 20 },
};
const COLUMNS = Object.keys(FORM);
const ANSWER = ["constellation", "constellation_words", "kind", "kind_words", "news_group", "item_use", "rocket", "satellites"];
const WITH_AN_ANSWER = ["constellation", "kind", "news_group", "item_use", "tokens_in", "tokens_cached", "tokens_out", "cost_usd"];

const isJson = (text) => { try { JSON.parse(text); return true; } catch { return false; } };

// Values of a wrong type go to `malformed` (400), values that break a rule to `refused` (422): the whole request, then.
export function checkReadings(readings, nowMs, malformed, refused) {
  readings.forEach((row, i) => {
    const path = `news_readings[${i}]`;
    const before = malformed.length;
    checkFields(row, COLUMNS, COLUMNS, path, malformed);
    if (malformed.length > before) return;
    for (const [field, form] of Object.entries(FORM)) {
      const value = row[field];
      if (value === null && form.null) continue;
      if (form.text) {
        if (typeof value !== "string") malformed.push(`${path}.${field}: must be text${form.null ? " or null" : ""}`);
        else if (Array.isArray(form.text) && !form.text.includes(value)) refused.push(`${path}.${field}: must be one of ${form.text.join(", ")}`);
        else if (!value.length || value.length > form.text || value.includes("\0")) refused.push(`${path}.${field}: must be 1 to ${form.text} characters, none of them NUL`);
      } else if (typeof value !== "number") malformed.push(`${path}.${field}: must be a number${form.null ? " or null" : ""}`);
      else if (value > form.most) refused.push(`${path}.${field}: must be at most ${form.most}`);
      else if (value < 0 || (form.whole && !Number.isSafeInteger(value))) refused.push(`${path}.${field}: must be ${form.whole ? "a whole number, " : ""}0 or more`);
    }
    if (malformed.length > before) return;
    if (!/^[0-9a-f]{64}$/.test(row.text_sha256)) refused.push(`${path}.text_sha256: must be 64 lowercase hex characters`);
    checkTime(`${path}.read_at`, row.read_at, nowMs, refused);
    if (row.rules_answer !== null && !isJson(row.rules_answer)) refused.push(`${path}.rules_answer: must be JSON text`);
    if (row.tokens_cached !== null && row.tokens_cached > (row.tokens_in ?? -1)) refused.push(`${path}.tokens_cached: more than tokens_in`);
    if ((row.outcome === "passed") !== (row.reason === null)) refused.push(`${path}.reason: a reading that passed has none, any other needs one`);
    if (row.outcome === "failed") {
      if (ANSWER.some((field) => row[field] !== null)) refused.push(`${path}: a failed attempt carries no answer`);
    } else {
      const missing = WITH_AN_ANSWER.filter((field) => row[field] === null);
      if (missing.length) refused.push(`${path}: an answer needs ${missing.join(", ")}`);
    }
  });
}

export const readingInserts = (env, readings, idempotencyKey) => readings.map((row) => env.DB.prepare(
  `INSERT INTO news_reading (run_id, ${COLUMNS.join(", ")}) VALUES ((SELECT id FROM run WHERE idempotency_key = ?)${", ?".repeat(COLUMNS.length)})`
).bind(idempotencyKey, ...COLUMNS.map((field) => row[field])));

// The answers that passed our checks, oldest first. `next` is the number to ask after for more, or null.
export async function handleReadings(request, env) {
  const limited = await rateLimit(request, env.PUBLIC_READS);
  if (limited) return limited;
  const after = new URL(request.url).searchParams.get("after") ?? "0";
  if (!/^[0-9]{1,15}$/.test(after)) return json(400, { error: "bad_request", problem: "query parameter 'after' must be a non-negative integer" });
  const { results } = await env.DB.prepare(
    `SELECT ${PUBLIC_FIELDS.join(", ")} FROM news_reading WHERE id > ? AND outcome = 'passed' ORDER BY id LIMIT ${PAGE + 1}`).bind(Number(after)).all();
  const readings = results.slice(0, PAGE);
  return json(200, { readings, next: results.length > PAGE ? readings.at(-1).id : null }, { "Cache-Control": "public, max-age=60" });
}
